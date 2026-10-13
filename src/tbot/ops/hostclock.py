"""Two clocks, and the time only one of them saw.

**The mistake this module exists for.** On 2026-10-06 a cycle began at 15:47:02
Eastern, the Mac went to sleep two seconds later and woke at 15:59:51. The
cycle resumed exactly where it had stopped, still holding the clock it had
begun with. Its session-end rule read "13 minutes to close", the order was
placed at about 16:00:06 -- after the bell -- the venue answered 417 "Order not
present", the order's fate was never established, and the position was carried
overnight (-$52.12 at the next morning's sale). An earlier cycle that day had
already sent an exit priced from a book 31 minutes old.

Nothing noticed, because every time budget in this process -- the 30-second
cycle deadline, the 15-second ingest budget, the 300-second watchdog -- is
measured on :func:`time.monotonic`, which on macOS is ``mach_absolute_time()``
and **does not advance while the machine sleeps**. To the process a 12-minute
sleep is zero seconds long, so a cycle that slept through the close still
believed it had used four.

The wall clock does advance. So a sleep is the difference between the two::

    hidden = (wall clock elapsed) - (monotonic clock elapsed)

is, to within clock slew, exactly the time the process was not running. A
cycle that ran for four seconds awake reads ~0 whatever the hour. A cycle that
slept twelve minutes reads ~720.

**What is built on it.** Two readings, one rule each, both in
:class:`~tbot.engine.Engine`:

* the cycle's own stopwatch (:class:`CycleWatch`): started when the loop makes
  the cycle's clock, read at every point an order could be sent. A cycle whose
  hidden time exceeds the limit sends nothing, says so, and arranges for the
  next cycle to reconcile with the venue before it decides anything;
* the loop's look at consecutive cycle starts (:func:`wake_between`): a gap
  well past the cadence in which the monotonic clock saw almost none of it is a
  wake from sleep *between* cycles, which no single cycle can see.

**What it is not.** It is not a watchdog and it does not stop the loop. It
cannot make a sleeping machine place a flatten before the bell -- nothing can.
It makes the process refuse to act on a clock and a book it has just learned
are stale, and to ask the venue what is true before it decides again.

Standard library only, on purpose: this is on the path that guards order
submission, and it must not be able to fail because something else did. Every
function here is total -- an unreadable clock reads as "no sleep seen", is said
once at ERROR, and never raises into a cycle.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from tbot.market_calendar import ET, can_submit_order

log = logging.getLogger(__name__)

__all__ = [
    "GAP_DEFAULT_S",
    "GAP_MAX_S",
    "GAP_MIN_S",
    "HOST_SLEEP_GAP_KEY",
    "STAGE_HOST_SLEEP_GAP",
    "STAGE_STALE_CLOCK",
    "WAKE_CADENCE_MULTIPLE",
    "CycleWatch",
    "HostClock",
    "Wake",
    "gap_threshold_s",
    "hidden_seconds",
    "real_host_clock",
    "wake_between",
]

HOST_SLEEP_GAP_KEY = "host_sleep_gap_s"
"""The config key. ``TBOT_HOST_SLEEP_GAP_S`` overrides it, like every key."""

GAP_DEFAULT_S = 20.0
"""How much hidden time makes a cycle a stale one, in seconds.

Twenty, and chosen against what is measured rather than what feels safe. A
healthy cycle is 10-23 seconds of *awake* time, in which the two clocks agree
to well under a second (NTP slew is parts per million). The smallest sleep that
matters -- a DarkWake nap in the middle of a cycle -- is 45 seconds. 20 sits
between them with room on both sides, and a legitimate wall-clock step (an NTP
correction of that size) is also a reason not to send on a clock that just
moved.
"""

GAP_MIN_S = 5.0
GAP_MAX_S = 300.0
"""The range the limit may take, from the environment or the settings table.

Below five seconds ordinary clock slew over a long cycle could trip it and the
bot would refuse healthy orders; above five minutes it is the watchdog's
timeout and the guard has stopped guarding. Outside the range the default is
used and the setting is said to be ignored -- a limit that a typo can switch
off is not a limit.
"""

WAKE_CADENCE_MULTIPLE = 3.0
"""A gap between consecutive cycle starts counts as a wake from sleep only if it
is more than this many cadences long. One missed beat is a slow cycle; three is
a machine that was not there."""

STAGE_HOST_SLEEP_GAP = "host_sleep_gap"
"""The name this stage is recorded under, in the cycle's errors, the refusal log
and the log line. ``app._refusal_code`` files ``<stage>: ...`` for this name as
a stage error, which the dashboard already renders ("a step failed")."""

STAGE_STALE_CLOCK = "stale_clock"
"""The second stage name: the cycle's clock has run past the bell although the
host never slept (a stall with both clocks running). Recorded the same way."""

HostClock = Callable[[], tuple[dt.datetime, float]]
"""Both clocks, read together: ``(wall clock as an aware datetime, monotonic
seconds)``. A callable so a test can put a machine to sleep without sleeping."""


def real_host_clock() -> tuple[dt.datetime, float]:
    """The real pair: UTC wall time (timezone-aware) and the monotonic clock.

    ``time.monotonic`` is looked up at call time, not bound at import, so the
    same patching that already steers the engine's own budgets steers this.
    """
    return dt.datetime.now(dt.UTC), time.monotonic()


_unusable_said = False


def _say_unusable(why: str) -> None:
    """ERROR once per process: an unreadable clock must not be silent, and must
    not be said every cycle either."""
    global _unusable_said
    if _unusable_said:
        return
    _unusable_said = True
    log.error("host clock guard: %s; the guard reads as 'no sleep seen' until "
              "the clock can be read, and the cycle goes on", why)


def hidden_seconds(wall_a: dt.datetime, mono_a: float,
                   wall_b: dt.datetime, mono_b: float) -> float:
    """Wall time that passed between two readings which the monotonic clock did
    not see, in seconds. Never negative, never raises.

    ``0.0`` for anything that cannot be compared: a naive datetime (a naive
    stamp is an error, never a guess at a zone), a non-finite number, or a wall
    clock that went backwards. Reading "unknown" as "no sleep" is the direction
    that leaves the bot behaving exactly as it did before this guard existed;
    it is said once at ERROR rather than being silent.
    """
    try:
        if wall_a.tzinfo is None or wall_b.tzinfo is None:
            _say_unusable("a naive wall-clock reading (a timestamp must be "
                          "timezone-aware)")
            return 0.0
        gap = (wall_b - wall_a).total_seconds() - (mono_b - mono_a)
    except Exception as exc:
        _say_unusable(f"the clocks could not be compared ({type(exc).__name__})")
        return 0.0
    if not math.isfinite(gap) or gap <= 0.0:
        return 0.0
    return gap


def gap_threshold_s(config: Mapping[str, object] | None) -> float:
    """The configured limit, or the default when it is absent or out of range.

    Read through the bot's own loader's dict, never from the environment
    directly. Never raises. A value outside :data:`GAP_MIN_S` to
    :data:`GAP_MAX_S`, a bool, or anything non-numeric falls back to
    :data:`GAP_DEFAULT_S`: the settings table and the environment loader refuse
    such a value before it gets here, and this is the last line for an engine
    built by hand.
    """
    try:
        raw = None if config is None else config.get(HOST_SLEEP_GAP_KEY)
    except Exception:
        raw = None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return GAP_DEFAULT_S
    value = float(raw)
    if not math.isfinite(value) or not GAP_MIN_S <= value <= GAP_MAX_S:
        return GAP_DEFAULT_S
    return value


@dataclass(frozen=True, slots=True)
class Wake:
    """A sleep found *between* two cycle starts."""

    slept_s: float
    wall_gap_s: float
    mono_gap_s: float


def wake_between(previous: tuple[dt.datetime, float],
                 current: tuple[dt.datetime, float], *,
                 cadence_s: float, threshold_s: float) -> Wake | None:
    """Did the host sleep between two looks at the clocks?

    Both conditions, as the brief for this guard states them: the wall clock
    saw more than :data:`WAKE_CADENCE_MULTIPLE` cadences go by, **and** the part
    of it the monotonic clock did not see exceeds ``threshold_s``. The second
    is what separates a sleep from a long cycle: a stage that stalled for ten
    minutes awake moves both clocks and leaves nothing hidden, and it is
    handled by the stage that stalled (and by the session check at the send),
    not by treating the next cycle as a wake.

    ``None`` for a normal cadence, a long awake cycle, a naive or unreadable
    reading, and a cadence that is not a positive number.
    """
    try:
        if not (isinstance(cadence_s, (int, float)) and math.isfinite(cadence_s)
                and cadence_s > 0):
            return None
        wall_gap = (current[0] - previous[0]).total_seconds()
        mono_gap = current[1] - previous[1]
        if wall_gap <= WAKE_CADENCE_MULTIPLE * cadence_s:
            return None
        slept = hidden_seconds(previous[0], previous[1], current[0], current[1])
        if slept <= threshold_s:
            return None
        return Wake(slept_s=slept, wall_gap_s=wall_gap, mono_gap_s=mono_gap)
    except Exception as exc:
        _say_unusable(f"consecutive cycle starts could not be compared "
                      f"({type(exc).__name__})")
        return None


class CycleWatch:
    """One cycle's pair of stopwatches, started when the cycle's clock is made.

    The cycle's clock (``cycle_now``) is what every rule in the engine reads --
    "13 minutes to close", "held 61 minutes", "the book is 4 seconds old" are
    all differences against it. It is correct only while the cycle is as long
    as it looks. This object is what says how long it has really been.

    Everything that reads the clocks goes through :attr:`clock`, so one fake
    serves a whole test and the production pair is two function calls.
    """

    __slots__ = ("clock", "cycle_now", "mono0", "said", "session_said",
                 "slept", "threshold_s", "wall0")

    def __init__(self, clock: HostClock, cycle_now: dt.datetime,
                 threshold_s: float) -> None:
        self.clock = clock
        self.cycle_now = cycle_now
        self.threshold_s = float(threshold_s)
        self.wall0, self.mono0 = clock()
        self.slept: tuple[float, float, float] | None = None
        """``(hidden, wall elapsed, monotonic elapsed)`` at the first reading
        over the limit. Sticky: a sleep that was seen cannot be unseen, and
        every later reading in the same cycle must agree it happened."""
        self.said = False
        """Whether the cycle's record already carries the sleep finding."""
        self.session_said = False
        """Whether it already carries the past-the-bell finding."""

    # ------------------------------------------------------------- readings
    def elapsed(self) -> tuple[float, float, float]:
        """``(hidden, wall elapsed, monotonic elapsed)`` since the cycle began."""
        wall, mono = self.clock()
        hidden = hidden_seconds(self.wall0, self.mono0, wall, mono)
        try:
            return hidden, (wall - self.wall0).total_seconds(), mono - self.mono0
        except Exception:
            return hidden, 0.0, 0.0

    def straddled(self) -> tuple[float, float, float] | None:
        """The finding if this cycle slept through more than the limit, else None.

        Sticky once it fires. Never raises.
        """
        if self.slept is not None:
            return self.slept
        try:
            found = self.elapsed()
        except Exception as exc:
            _say_unusable(f"the cycle's clocks could not be read "
                          f"({type(exc).__name__})")
            return None
        if found[0] > self.threshold_s:
            self.slept = found
            return found
        return None

    def current(self) -> dt.datetime:
        """The cycle's clock advanced by the wall time that has really passed.

        **Not** ``datetime.now()``, and the difference is the reason it works in
        a test and in a replay: the engine's clock is whatever the caller said
        it was, and the real one is unrelated to it. This is the cycle's clock
        moved on by the *elapsed* real time, so for a cycle that has run two
        seconds it is two seconds past the cycle's clock in production and in a
        test that drives a 2026-09-03 session on a 2026-10-13 machine alike.
        """
        wall, _ = self.clock()
        moved = (wall - self.wall0).total_seconds()
        return self.cycle_now + dt.timedelta(seconds=max(0.0, moved))

    # ------------------------------------------------------------- refusals
    def sleep_note(self, where: str) -> str | None:
        """The cycle record's sentence for a straddled cycle, or ``None``."""
        found = self.straddled()
        if found is None:
            return None
        hidden, wall_s, mono_s = found
        return (
            f"{STAGE_HOST_SLEEP_GAP}: the host slept {hidden:.0f}s inside this "
            f"cycle (the wall clock advanced {wall_s:.0f}s and the monotonic "
            f"clock {mono_s:.0f}s; the limit is {self.threshold_s:.0f}s), "
            f"found {where}. The clock and every price this cycle holds are "
            f"{wall_s:.0f}s old, so nothing was sent; the next cycle starts on "
            f"a fresh clock and reconciles with the venue before it decides "
            f"anything")

    def session_note(self) -> str | None:
        """The sentence for a cycle whose clock has run past the bell, or None.

        The check that makes "session end is judged on the wall clock at the
        moment of sending" true in a stall that is *not* a sleep. A cycle that
        began at 15:47 and was held for thirteen minutes by a hung call still
        reads "13 min to close" and still builds a flatten; the exchange is
        shut by the time it would be sent.
        """
        try:
            now = self.current()
            allowed, why = can_submit_order(now)
        except Exception as exc:
            _say_unusable(f"the session could not be read at the current "
                          f"clock ({type(exc).__name__})")
            return None
        if allowed:
            return None
        _, wall_s, _ = self.elapsed()
        return (
            f"{STAGE_STALE_CLOCK}: this cycle's clock "
            f"({self.cycle_now.astimezone(ET):%H:%M:%S} ET) is {wall_s:.0f}s "
            f"old and the exchange is not open at the wall clock now "
            f"({now.astimezone(ET):%H:%M:%S} ET, {why}). An order priced and "
            f"timed on the old clock would reach the venue outside the "
            f"session, so nothing was sent")
