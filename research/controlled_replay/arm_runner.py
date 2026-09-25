"""Builds and drives one arm, cycle by cycle, on the replay clock.

DESIGN §4.2-§4.4 (`docs/audit/DESIGN-controlled-replay.md`), build plan
group G2 (§8).

This is the in-process driver an orchestrator (group G4's `orchestrate.py`,
not built yet) will eventually wrap in a subprocess and talk to over the
§4.3 pipe (`BOOT{at, env}` / `CYCLE{at, inputs}` / `FILL?{order}` / `STOP`).
Everything that protocol needs is here as a plain, directly-callable API --
`ArmRunner.boot` and `ArmRunner.run_cycle` -- so it is fully testable with
fakes and small fixtures, never a real subprocess, a real `tbot` export, the
live ledger or a pipe (CLAUDE.md "tests first"; DESIGN §8: "Tests use
fixtures and small fake arms; they never read the live ledger, the live log
or `~/.trading-bot/replay_captures`, and never create git worktrees inside
the repo").

Two invariants live here, not in `isolation.py` -- CR-2a's own scope note
says so explicitly ("The per-SHA seam probe, the arm process and runner,
and the §4.4 monotonic-deadline handling are a later wave and are not
implemented here"):

* **§4.3, the decision clock.** "The runner freezes the clock at `at`...
  for the whole cycle." Every cycle here runs inside
  `isolation.frozen_clock(at)`, wrapping the arm's own `run_once` call, so
  code that reads the wall clock directly (F16 lists about ten call sites
  that do exactly this instead of threading the cycle's own `now` through)
  sees `at`, not real time.
  `test_the_arm_decided_on_the_wall_clock_not_the_replay_clock` is the
  regression guard.
* **§4.4, the monotonic budget.** "A replay has no network latency, so
  without intervention the ingest budget..., the cycle deadline... and the
  discovery floor... would never bind." `MonotonicHarnessClock` patches
  `time.monotonic` and `time.perf_counter` from **one shared offset**, so a
  recorded chain-fetch duration advances both identically and a budget
  stage reading either one sees the same elapsed time. Patching only one of
  the two -- the mistake `test_the_monotonic_budget_diverged_silently`
  guards against -- would let a stage that happens to read the other see
  zero elapsed time while its sibling correctly sees the recorded duration:
  an invisible, silent disagreement about how much time the cycle took,
  with nothing that raises to say so.

This module never imports `tbot` either, for the reason `seams.py` gives:
the arm runner must work for whichever SHA the caller already imported on
that arm's own `sys.path` (H7), not one this module is pinned to.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from research.controlled_replay import isolation, seams

__all__ = [
    "ArmRunner",
    "CycleResult",
    "MonotonicHarnessClock",
    "SleepOnDecisionPath",
]


# ---------------------------------------------------------------------------
# §4.4: the monotonic/perf_counter budget clock
# ---------------------------------------------------------------------------


class SleepOnDecisionPath(RuntimeError):
    """§4.3: "`time.sleep` advances the harness clock and is counted. It
    must be 0 on the decision path." Raised the moment a frozen cycle calls
    `time.sleep` at all -- see `MonotonicHarnessClock`'s own docstring for
    why this voids the segment rather than merely being logged."""


@dataclass
class MonotonicHarnessClock:
    """§4.4: a `time.monotonic` / `time.perf_counter` stand-in that only
    moves when told to, from **one shared offset**, so the two can never
    silently diverge from each other.

    Not entered automatically at construction -- `ArmRunner.run_cycle` owns
    entering/exiting it once per cycle, resetting the offset to zero each
    time. Nothing in the design says a cycle's monotonic budget should
    carry over into the next one (each cycle has its own ingest/discovery/
    deadline budgets, §4.4), so this makes no such claim on its own.

    `time.sleep` is patched too: it advances the same offset and is
    counted, never actually sleeping (§4.3: "`time.sleep` advances the
    harness clock and is counted. It must be 0 on the decision path.") --
    and then raises, rather than merely recording a nonzero count for a
    later validation pass to notice. Every seam above the network boundary
    (§3.2) is replaced with a recorded fetch before a cycle ever runs, so
    nothing on the decision path should ever legitimately reach a real
    backoff sleep; one that does means a live code path (the retry/jitter
    logic in `data/fetch.py`, per F16) was reached after all, which is void
    for the same reason H5's network guard voids a segment on any socket
    attempt rather than merely counting it (§2: "One attempt on any cycle
    voids the segment; it is not counted as a stage error").
    """

    _base_monotonic: float = field(default=0.0, init=False, repr=False)
    _base_perf_counter: float = field(default=0.0, init=False, repr=False)
    _offset: float = field(default=0.0, init=False)
    _sleep_count: int = field(default=0, init=False)
    _sleep_total_s: float = field(default=0.0, init=False)
    _active: bool = field(default=False, init=False, repr=False)
    _originals: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    @property
    def sleep_count(self) -> int:
        return self._sleep_count

    @property
    def sleep_total_s(self) -> float:
        return self._sleep_total_s

    @property
    def elapsed_s(self) -> float:
        return self._offset

    def advance(self, seconds: float) -> None:
        """Move the shared offset forward by `seconds`. Both `time.monotonic`
        and `time.perf_counter` see the same new elapsed time immediately
        (that is the whole point: one offset, read by both)."""
        if seconds < 0:
            raise ValueError(f"MonotonicHarnessClock.advance: negative duration {seconds!r}")
        self._offset += seconds

    def _fake_monotonic(self) -> float:
        return self._base_monotonic + self._offset

    def _fake_perf_counter(self) -> float:
        return self._base_perf_counter + self._offset

    def _fake_sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError(f"time.sleep called with a negative duration {seconds!r}")
        self._sleep_count += 1
        self._sleep_total_s += seconds
        self._offset += seconds
        raise SleepOnDecisionPath(
            f"time.sleep({seconds!r}) was called on the frozen decision path; "
            "the recorded replay has no network latency for it to be waiting on "
            "(§4.3/§4.4) -- this segment is void, same as an H5 network attempt"
        )

    def __enter__(self) -> MonotonicHarnessClock:
        if self._active:
            raise RuntimeError("MonotonicHarnessClock is not reentrant")
        self._base_monotonic = time.monotonic()
        self._base_perf_counter = time.perf_counter()
        self._offset = 0.0
        self._sleep_count = 0
        self._sleep_total_s = 0.0
        self._originals = {
            "monotonic": time.monotonic,
            "perf_counter": time.perf_counter,
            "sleep": time.sleep,
        }
        time.monotonic = self._fake_monotonic
        time.perf_counter = self._fake_perf_counter
        time.sleep = self._fake_sleep
        self._active = True
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        time.monotonic = self._originals["monotonic"]
        time.perf_counter = self._originals["perf_counter"]
        time.sleep = self._originals["sleep"]
        self._active = False


# ---------------------------------------------------------------------------
# Driving one arm
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CycleResult:
    """§6.1's per-cycle JSONL line draws from this: `at`, whatever the
    arm's own `run_once` returned, and the §4.4 budget bookkeeping
    (`sleeps` must be 0; that is checked by validation, group G5, not
    raised here for anything other than an actual `time.sleep` call --
    see `SleepOnDecisionPath`)."""

    at: dt.datetime
    result: Any
    monotonic_elapsed_s: float
    sleep_count: int
    sleep_total_s: float


@dataclass
class ArmRunner:
    """Drives one already-built arm, cycle by cycle, on the replay clock.

    Built by :meth:`boot` in the ordinary case; the bare constructor is
    also used directly by tests that want to drive `run_cycle` against a
    fake `app` without going through a full seam probe (exactly as CR-2a's
    own isolation tests use fixtures instead of a real arm).
    """

    app: Any
    harness_clock: MonotonicHarnessClock = field(default_factory=MonotonicHarnessClock)

    @classmethod
    def boot(
        cls,
        *,
        at: dt.datetime,
        env: Mapping[str, str],
        build_fn: Callable[..., Any],
        broker: Any,
        extract_targets: Callable[[Any], seams.SeamTargets],
        adapters: seams.RecordedAdapters,
    ) -> ArmRunner:
        """§4.2-§4.3: probe `build`, build frozen at the boot instant, then
        probe and fail-closed-install everything else.

        `build_fn` is called *inside* `isolation.frozen_clock(at)`, matching
        §3.1: "`build()` runs frozen at the boot instant, so
        `_seed_todays_spend` sees the boot time." `extract_targets` is
        supplied by the caller (the orchestrator, group G4) because pulling
        an arm's `dashboard`/`engine`/clients back out of whatever `build_fn`
        returned is inherently SHA-specific, exactly the kind of thing this
        module and `seams.py` are built never to hard-code (their own module
        docstrings: "This module never imports tbot").

        Raises `seams.MissingSeamError` -- never replaced by a guess, never
        partially built -- if `build` itself is not a valid seam, or if any
        seam `extract_targets` reports is missing.
        """
        build_probe = seams.probe_seams(seams.SeamTargets(build_fn=build_fn), required=("build",))
        build_probe.require()

        with isolation.frozen_clock(at):
            app = build_fn(env=dict(env), broker=broker)

        targets = extract_targets(app)
        replacements: dict[str, Any] = {}
        if targets.app is None:
            replacements["app"] = app
        if targets.build_fn is None:
            replacements["build_fn"] = build_fn
        if replacements:
            targets = dataclasses.replace(targets, **replacements)

        probe = seams.probe_seams(targets)
        probe.require()
        seams.install_seams(targets, adapters, probe=probe)

        return cls(app=targets.app)

    def run_cycle(
        self, at: dt.datetime, inputs: Sequence[Mapping[str, Any]] = ()
    ) -> CycleResult:
        """§4.3: "The runner freezes the clock at `at`, calls `run_once(at)`,
        and answers `RESULT{...}`." §4.3 also requires: "The runner rejects
        any item with `visible_at > at`; that is the H8 check at the arm
        end" -- done here via `isolation.assert_no_future_data` before the
        clock is even frozen, so a future-dated input can never reach the
        arm's own code at all.

        The §4.4 monotonic budget clock runs for the whole call, entered
        **after** `frozen_clock` and exited **before** it comes back out
        (`with isolation.frozen_clock(at), self.harness_clock:`) -- freezegun
        itself patches `time.monotonic`/`time.perf_counter` to a *constant*
        frozen value once it is asked to freeze anything in the same
        process, so if the harness clock were entered first, `frozen_clock`
        entering second would silently overwrite its patch with freezegun's
        own non-advancing one for the rest of the cycle: every budget would
        read a permanently frozen elapsed time of zero regardless of how
        much `self.harness_clock.advance(...)` credited, with nothing that
        raises to say so. Entering the harness clock second, so it patches
        *over* freezegun's monotonic/perf_counter (and restores them back to
        freezegun's, not the real ones, on the way out), is what keeps a
        stage inside `run_once` seeing only the elapsed time this cycle's
        own recorded durations granted it -- never real wall time, and never
        a silently different answer from its sibling clock.
        """
        isolation.assert_no_future_data(inputs, at)

        with isolation.frozen_clock(at), self.harness_clock:
            result = self.app.run_once(at)

        return CycleResult(
            at=at,
            result=result,
            monotonic_elapsed_s=self.harness_clock.elapsed_s,
            sleep_count=self.harness_clock.sleep_count,
            sleep_total_s=self.harness_clock.sleep_total_s,
        )
