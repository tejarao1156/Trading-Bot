"""N16 slice 1 (19 Nov 2026): the loop's part of "the Sell button acts at once".

Today a Sell click waits for the next cycle (25, 34 and 47 s on 19 Nov), then for the chain read
before the exit stage. The loop now reads the manual-close request table every second inside its idle
wait while a lot is held, and a pending request runs an exit-only pass (``Engine.run_requested_exits``,
which the exit group writes) on the loop's own thread. The Sell NEVER wakes the loop: a bare
``_wake.set()`` would run cycles back to back. The pass is not a cycle, so the next cycle keeps its
deadline.

Nothing here sleeps or sends a request: the wake event and the clock are fakes, the engine is a stand-in
with the interface the plan fixes (``run_requested_exits(now, occ_symbols) -> list[ExitResult]``,
``manual_close_attempts``, ``manual_close_refresh``), and the ledger is a real, tiny SQLite file. Every
test is named after a way the lane goes wrong.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import itertools
import logging
import re
import textwrap
import threading
import time
import types

import pytest

import tbot.app as app_module
from tbot.app import (
    LANE_MAX_READ_ATTEMPTS,
    LANE_MIN_GAP_S,
    LANE_MIN_ROOM_S,
    LANE_POLL_S,
    Application,
    HeldWatch,
    _lane_line,
)
from tbot.broker.base import Fill
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.manual_close import insert_request, load_requests
from tbot.storage.trades import _contract_id
from tbot.web.api import DashboardState
from tests.test_held_watch_loop import Builder, Clock, Wake

OCC = "TSLA261204P00360000"
OCC2 = "TSLA261204P00350000"
#: 10:00 ET on Fri 20 Nov 2026: inside the session.
WALL0 = dt.datetime(2026, 11, 20, 15, 0, 0, tzinfo=dt.UTC)
#: 17:00 ET the same day: after the close.
AFTER_CLOSE = dt.datetime(2026, 11, 20, 22, 0, 0, tzinfo=dt.UTC)

#: Every stage of ``run_once`` that is not under test here, as a no-op.
QUIET_STAGES = (
    "_record_history", "_record_premarket", "_record_macd_rsi", "_run_macd_rsi_watcher",
    "_settle_postmortems", "_record_observability", "_record_refusals", "_run_lab",
    "_run_parameter_candidates", "_record_long_term_giveback_shadow",
    "_record_long_term_trend_shadow", "_learn", "_run_parameter_tuner_nightly", "_run_vrp_shadow",
    "_run_shadow_auto_promotion", "_run_drive_earn_back_nightly", "_resolve_shadow_due",
    "_mirror_ledger", "_apply_capital_events", "_observe_cadence", "_publish_live_tiers")


@pytest.fixture(autouse=True)
def _no_signal_handlers(monkeypatch):
    monkeypatch.setattr(app_module.signal, "signal", lambda *a, **k: None)


def _cycle_result() -> CycleResult:
    return CycleResult(at=WALL0, level=Level.L4_FULL, market_open=True, news_items=0,
                       clusters=0, candidates=0)


# ---------------------------------------------------------------- the fakes
@dataclasses.dataclass(frozen=True, slots=True)
class FakeExitResult:
    """The plan's ``ExitResult`` fields (the exit group's dataclass is the real one)."""

    occ_symbol: str
    outcome: str = "failed"
    words: str = "no fresh read: the next cycle sells it"
    limit: float | None = None
    reconcile_ran: bool = False
    reconcile_at: dt.datetime | None = None
    read_requests: int = 0
    read_note: str = ""
    read_at: dt.datetime | None = None
    order_at: dt.datetime | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class FakeAttempt:
    """The plan's ``ManualAttempt`` fields."""

    request_symbol: str
    phase: str
    at: dt.datetime
    lane: bool
    limit: float | None
    words: str


class HookWake(Wake):
    """The held-watch tests' fake event, plus: a hook runs after each wait that moved the clock (a
    click arrives while the loop waits), and ``sets`` counts every ``set`` (a stop or a bare wake)."""

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock)
        self.sets = 0
        self.hooks: list = []

    def wait(self, timeout=None) -> bool:
        out = super().wait(timeout)
        if not out:
            for hook in list(self.hooks):
                hook(self.clock.t)
        return out

    def set(self) -> None:
        self.sets += 1
        super().set()


class LaneEngine:
    """What the loop reads from the engine, with the exit group's interface. ``pass_s`` is how long a
    pass takes on the fake clock; ``close`` makes the pass close its lots (the book loses them)."""

    def __init__(self, portfolio: Portfolio, clock: Clock, *, pass_s: float = 5.0,
                 mode: str | None = "act", close: bool = False) -> None:
        self.portfolio = portfolio
        self.clock = clock
        self.broker = types.SimpleNamespace(venue="webull")
        self.held_reads = object()
        self.mode = mode
        self.pass_s = pass_s
        self.close = close
        self.manual_close_requested = frozenset()
        self.manual_close_refresh = None
        self.manual_close_attempts: dict = {}
        self.last_exit_look: dict = {}
        self.last_snapshot = None
        self.last_clusters: list = []
        self.passes: list[tuple[float, list[str], frozenset]] = []
        self.now_errors: list[str] = []
        self.hook_calls = 0
        self.in_tick = False
        self.passed_inside_tick = False
        self.on_pass = None
        self.during_tick = None
        self.tick_s = 0.0

    def _held_read_mode(self) -> str | None:
        return self.mode

    def run_requested_exits(self, now, occ_symbols):
        # the engine's precondition on `now`: an aware instant, and the host's current one (the pass
        # judges a read's age against it). Collected, not raised: the app catches a raise from the pass
        # and a raise here would hide the defect; the `rig` teardown asserts none was collected.
        if not isinstance(now, dt.datetime) or now.tzinfo is None:
            self.now_errors.append(f"naive or missing now: {now!r}")
        elif abs((now - self.clock.host_clock()[0]).total_seconds()) > 1.0:
            self.now_errors.append(f"stale now: {now!r} against {self.clock.host_clock()[0]!r}")
        self.passes.append((self.clock.t, list(occ_symbols), self.manual_close_requested))
        self.passed_inside_tick = self.passed_inside_tick or self.in_tick
        if self.on_pass is not None:
            self.on_pass()
        self.clock.t += self.pass_s
        out = []
        for occ in occ_symbols:
            self.manual_close_attempts[occ] = FakeAttempt(
                occ, "failed", self.clock.host_clock()[0], True, None, "no fresh read")
            out.append(FakeExitResult(occ))
        if self.close:
            for pos in list(self.portfolio.open_positions):
                if pos.occ_symbol in occ_symbols:
                    self.portfolio.apply_fill(
                        Fill(occ_symbol=pos.occ_symbol, quantity=-pos.quantity, price=1.5,
                             fees=0.1, filled_at=self.clock.host_clock()[0], spread_at_fill=0.1,
                             venue="webull"), fill_key=f"close-{pos.occ_symbol}")
        return out

    # the cycle-side surface `run_once` reads
    def begin_cycle(self, at):
        return None

    def tick(self, at):
        self.in_tick = True
        try:
            if self.during_tick is not None:
                self.during_tick()
            # the engine calls its T0 hook from inside the tick (the top of `_run_exits`): it may only
            # re-read the request table, never run a pass
            if self.manual_close_refresh is not None:
                self.hook_calls += 1
                self.manual_close_refresh()
            self.clock.t += self.tick_s
        finally:
            self.in_tick = False
        return CycleResult(at=at, level=Level.L4_FULL, market_open=True, news_items=0,
                           clusters=0, candidates=0)

    def marks(self):
        return {}

    def protection_readings(self):
        return {}


class Rig:
    """A hand-built ``Application`` with a real ledger, a fake clock and one held lot per symbol."""

    def __init__(self, tmp_path, monkeypatch, *, held=(OCC,), config_extra=None, with_watch=False,
                 pass_s=5.0, mode="act", close=False, wall=WALL0) -> None:
        self.clock = Clock(base=wall)
        self.wake = HookWake(self.clock)
        self.conn = connect(tmp_path / f"t{id(self)}.sqlite3")
        migrate(self.conn)
        pf = Portfolio(starting_cash=5000.0)
        for occ in held:
            pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.1, filled_at=wall,
                               spread_at_fill=0.1, venue="webull"))
        self.engine = LaneEngine(pf, self.clock, pass_s=pass_s, mode=mode, close=close)
        config = {"cycle_seconds": 60.0, "host_sleep_gap_s": 20.0, "manual_close_fast_lane": True,
                  "manual_close_enabled": True, "profile": "paper", **(config_extra or {})}
        state = DashboardState(config={"symbol": "TSLA", "capital": 5000.0, "cycle_seconds": 60},
                               portfolio=pf)
        self.app = Application(config=config, engine=self.engine, fetcher=None, registry=None,
                               dashboard=state, conn=self.conn)
        self.app._wake = self.wake
        self.app._lane_clock = self.clock.host_clock
        self.app._lane_loop_ok = True
        self.builder = None
        if with_watch:
            self.builder = Builder(self.clock)
            self.app.held_watch = HeldWatch(
                builder=self.builder, mode="publish", seconds=5.0, max_requests_per_60s=12,
                suspend_warm=True, recorder=None, host_clock=self.clock.host_clock)
        monkeypatch.setattr(app_module, "refresh_rates", lambda **k: None)

    def click(self, occ: str = OCC) -> int:
        """The route's one INSERT, stamped with the fake wall clock."""
        wall = self.clock.host_clock()[0]
        request = insert_request(self.conn, occ_symbol=occ, requested_at=wall, source="dashboard")
        self.conn.commit()
        return request.id

    def click_at(self, t: float, occ: str = OCC) -> None:
        """A click that arrives once the fake clock reaches ``t`` (once)."""
        done: list[float] = []

        def hook(now: float) -> None:
            if now >= t and not done:
                done.append(now)
                self.click(occ)

        self.wake.hooks.append(hook)

    def quiet_stages(self) -> None:
        for name in QUIET_STAGES:
            setattr(self.app, name, lambda *a, **k: None)
        self.app._venue_status = lambda at: None


@pytest.fixture()
def rig(tmp_path, monkeypatch):
    made: list[Rig] = []

    def make(**kw) -> Rig:
        r = Rig(tmp_path, monkeypatch, **kw)
        made.append(r)
        return r

    yield make
    for r in made:
        r.conn.close()
        assert r.engine.now_errors == [], r.engine.now_errors


@pytest.fixture()
def lines():
    """Every message the application's own logger writes (``build`` can drop a caplog handler)."""
    seen: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    handler = _Keep(level=logging.DEBUG)
    old = app_module.log.level
    app_module.log.addHandler(handler)
    app_module.log.setLevel(logging.DEBUG)
    yield seen
    app_module.log.removeHandler(handler)
    app_module.log.setLevel(old)


def _run_cycles(r: Rig, n: int) -> list[float]:
    """``Application.run`` for ``n`` cycles of the fake (a cycle costs no fake time; a stop on the
    last one). Returns the fake clock at each cycle's start."""
    starts: list[float] = []

    def run_once(now=None):
        starts.append(r.clock.t)
        if len(starts) == n:
            r.app.request_stop()
        return _cycle_result()

    r.app.run_once = run_once                          # type: ignore[method-assign]
    r.app.run(max_cycles=None)
    return starts


# ================================================================== the click is seen at once
def test_a_sell_click_waited_for_the_next_cycle(rig):
    """The mistake: a click at 10 s into a 60 s gap waited for the next cycle start (and then for its
    chain read). The pass runs within a second of the click, the loop does not return early, and the
    next cycle starts at the ORIGINAL deadline."""
    r = rig(close=True)                                   # the sale closes the lot: one pass is enough
    r.click_at(10.0)
    starts = _run_cycles(r, 2)
    assert len(r.engine.passes) == 1, r.engine.passes
    t_pass, symbols, handed = r.engine.passes[0]
    assert symbols == [OCC]
    assert 10.0 <= t_pass <= 10.0 + LANE_POLL_S + 1e-9, (
        f"the pass ran at {t_pass}: the click landed at 10.0 and the poll is {LANE_POLL_S}s")
    assert handed == frozenset({OCC}), "the engine was not handed the request before the pass"
    assert starts[0] == 0.0 and 59.0 <= starts[1] <= 60.0 + 1e-9, (
        f"the next cycle started at {starts[1]}, not at its own deadline: the pass moved it")


def test_the_poll_ran_cycles_back_to_back(rig):
    """The mistake the design avoids: waking the loop for a Sell. ``_watch_period`` returns on a set,
    the event stays set, and every gap after it returns at once: cycles run back to back. Here a Sell
    arrives in each of three gaps and the lane runs for each: ``_wake`` is never set by a Sell, every
    cycle starts a full minute after the last, and the idle wait is never cut short."""
    r = rig()
    for t in (10.0, 70.0, 130.0):
        r.click_at(t)

    def resolve_after_pass():
        r.conn.execute("UPDATE manual_close_request SET status='applied' WHERE status='pending'")
        r.conn.commit()

    r.engine.on_pass = resolve_after_pass
    starts = _run_cycles(r, 4)
    assert len(r.engine.passes) == 3, r.engine.passes
    assert r.wake.sets == 1, f"a Sell set the wake event ({r.wake.sets} sets; one is the final stop)"
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert all(59.0 <= g <= 60.0 + 1e-9 for g in gaps), f"cycles were not a minute apart: {starts}"


def test_the_watch_gap_polled_the_table_and_kept_the_cadence(rig):
    """The same, inside the held-position watch's gap (``_watch_period`` waits in 5 s ticks): the lane
    cuts the waits into 1 s slices, the watch still ticks, and the gap ends at the deadline."""
    r = rig(with_watch=True)                              # the pass does not close the lot
    r.clock.t = 10.0
    r.click_at(20.0)
    r.app._watch_until(60.0)
    assert r.clock.t == pytest.approx(60.0, abs=0.01), "a pass moved the next cycle's start"
    assert 1 <= len(r.engine.passes) <= LANE_MAX_READ_ATTEMPTS
    assert 20.0 <= r.engine.passes[0][0] <= 21.0 + 1e-9
    assert r.wake.sets == 0
    assert len(r.builder.calls) >= 3, "the watch stopped reading the held contracts"


def test_a_sell_request_set_the_wake_event(rig):
    """The wake event is the stop event too. A request row never sets it, and the lane's wait returns
    False (not a wake) at the timeout even though a pass ran inside it."""
    r = rig(close=True)
    r.click_at(3.0)
    assert r.app._gap_wait(20.0) is False
    assert len(r.engine.passes) == 1
    assert r.wake.sets == 0 and r.wake.is_set() is False


def test_with_the_fast_lane_off_the_gap_was_the_plain_wait(rig, monkeypatch):
    """Equivalence: with the switch off the idle wait is ONE ``wait`` of the cycle's remainder (the
    held-watch tests count them), and the request table is not read at all."""
    def boom(*a, **k):
        raise AssertionError("the request table was read with the fast lane off")

    monkeypatch.setattr(app_module, "manual_close_pending_by_symbol", boom)
    r = rig(config_extra={"manual_close_fast_lane": False})
    r.click_at(10.0)
    starts = _run_cycles(r, 2)
    assert len(r.wake.waits) == 1, r.wake.waits
    assert 59.0 < r.wake.waits[0] <= 60.0
    assert r.engine.passes == [] and starts[1] == pytest.approx(60.0, abs=1.0)


@pytest.mark.parametrize("why, kw", [
    ("no lot is held", {"held": ()}),
    ("the exchange is shut", {"wall": AFTER_CLOSE}),
    ("the read is in shadow", {"mode": "shadow"}),
    ("the read is off", {"mode": "off"}),
])
def test_the_gap_polled_when_the_lane_could_not_sell(rig, monkeypatch, why, kw):
    """The poll runs only when a pass could act: a lot held, the exchange in session, the read in
    ``act``. Otherwise the wait is the plain one: a poll that cannot sell is a SELECT a second for
    nothing."""
    def boom(*a, **k):
        raise AssertionError(f"the request table was polled ({why})")

    monkeypatch.setattr(app_module, "manual_close_pending_by_symbol", boom)
    r = rig(**kw)
    assert r.app._lane_poll_on() is False, why
    assert r.app._gap_wait(30.0) is False
    assert r.wake.waits == [30.0], r.wake.waits


def test_the_lane_ran_on_a_finite_run(rig):
    """``--once``, ``--cycles N`` and a test calling ``run_once`` asked for a count and read what came
    back: the lane is for the service (an indefinite run)."""
    r = rig()
    r.app._lane_loop_ok = True                            # whatever an earlier run left behind
    r.app.run_once = lambda now=None: _cycle_result()     # type: ignore[method-assign]
    r.click_at(5.0)
    r.app.run(max_cycles=1)
    assert r.app._lane_loop_ok is False
    assert r.engine.passes == [], "a finite run polled the request table"
    assert len(r.wake.waits) == 1, r.wake.waits

    r2 = rig()
    r2.app._lane_loop_ok = False
    _run_cycles(r2, 1)
    assert r2.app._lane_loop_ok is True, "an indefinite run did not turn the lane on"


def test_a_stop_asked_during_a_pass_was_lost(rig):
    """A stop (SIGTERM) arrives while the pass runs: it sets the event and the flag. The wait ends at
    once afterwards and no second pass starts."""
    r = rig()
    r.click_at(2.0)
    r.engine.on_pass = lambda: r.app.request_stop()
    assert r.app._gap_wait(60.0) is True, "the wait ignored the stop asked during the pass"
    assert len(r.engine.passes) == 1


def test_the_deadline_moved_by_a_pass(rig):
    """A slow pass that starts with enough room (9 s left, the margin is 8) can still run past the
    deadline (the next cycle starts late by the rest of the pass, at most about ``LANE_MIN_ROOM_S``
    when the pass is the worst case: said, not hidden) and the wait returns at once afterwards: it never
    waits another slice, and the pass is the only thing that made it longer than the deadline."""
    r = rig(pass_s=12.0)
    r.clock.t = 50.0
    r.click_at(51.0)
    assert r.app._gap_wait(10.0) is False
    assert r.clock.t == pytest.approx(63.0), r.clock.t
    assert len(r.engine.passes) == 1


# ===================================================================== the limits of a pass
def test_a_wake_storm_sent_a_request_a_second(rig):
    """Ten pending requests and a hundred polls: ONE pass takes all ten symbols; at least
    ``LANE_MIN_GAP_S`` between passes; at most ``LANE_MAX_READ_ATTEMPTS`` passes per request; then
    the lane leaves them to the cycle."""
    held = tuple(f"TSLA2612{d:02d}P00350000" for d in range(11, 21))
    r = rig(held=held)
    for occ in held:
        r.click(occ)
    assert r.app._gap_wait(100.0) is False
    times = [t for t, _s, _h in r.engine.passes]
    assert len(times) == LANE_MAX_READ_ATTEMPTS, times
    assert all(b - a >= LANE_MIN_GAP_S for a, b in itertools.pairwise(times)), times
    assert all(sorted(s) == sorted(held) for _t, s, _h in r.engine.passes), (
        "a pass did not take every pending symbol at once")
    # a cycle clears the memory: the next minute gets its passes again
    r.engine.passes.clear()
    r.app._lane_memory.clear()
    r.clock.t += 10.0
    assert r.app._gap_wait(10.0) is False
    assert len(r.engine.passes) >= 1


def test_a_second_click_ran_a_second_pass_a_second_later(rig):
    """The gap between passes is global, not only per request: a second click one second after a pass
    (another lot) waits for ``LANE_MIN_GAP_S`` from the first pass. A flood of different symbols
    cannot spin the venue path either."""
    r = rig(held=(OCC, OCC2), pass_s=0.5)
    r.click_at(3.0, OCC)
    r.click_at(4.0, OCC2)
    assert r.app._gap_wait(30.0) is False
    times = [t for t, _s, _h in r.engine.passes]
    assert len(times) >= 2, times
    assert times[1] - times[0] >= LANE_MIN_GAP_S - 1e-9, (
        f"a second pass ran {times[1] - times[0]:.1f}s after the first: {times}")
    assert r.engine.passes[1][1] == [OCC2, OCC] or r.engine.passes[1][1] == [OCC, OCC2]


def test_the_lane_candidates_ignored_the_excluded_lot(rig):
    """The checkpoint excludes the symbols the cycle's own exit stage saw (it just offered them)."""
    r = rig(held=(OCC, OCC2))
    r.click(OCC)
    r.click(OCC2)
    pending = {q.occ_symbol: q for q in load_requests(r.conn, status="pending")}
    assert r.app._lane_candidates(pending, 0.0) == sorted([OCC, OCC2])
    assert r.app._lane_candidates(pending, 0.0, frozenset({OCC})) == [OCC2]
    assert r.app._lane_candidates({OCC: pending[OCC]}, 0.0, frozenset({OCC})) == []
    held_elsewhere = {"TSLA990101P00100000": pending[OCC]}
    assert r.app._lane_candidates(held_elsewhere, 0.0) == [], "a symbol not held here was a candidate"


def test_a_stop_was_already_asked_when_the_poll_looked(rig):
    """After a stop (or a restart request) no pass starts, from any trigger: the process is going down
    and a pass is an order path."""
    r = rig()
    r.click(OCC)
    r.app._stop = True
    assert r.app._poll_sell_lane("after-cycle") is False
    r.app._stop = False
    r.app._restart_loop = True
    assert r.app._poll_sell_lane("checkpoint") is False
    assert r.engine.passes == []
    r.app._restart_loop = False
    assert r.app._poll_sell_lane("poll") is True


def test_the_lane_memory_outlived_the_cycle(rig):
    """The per-request pass counts are per cycle: a request that used its passes gets them again
    each minute, because ``run_once`` clears the memory at its start."""
    r = rig()
    r.quiet_stages()
    r.app._lane_memory[7] = [LANE_MAX_READ_ATTEMPTS, 0.0]
    r.app.run_once(WALL0)
    assert r.app._lane_memory == {}


def test_the_lane_offered_a_lot_the_cycle_had_just_offered(rig):
    """The checkpoint after the tick sells a click that landed after the cycle's pickup; it must not
    sell again a request the cycle's own exit stage saw (the cycle attempted it a second ago)."""
    r = rig()
    r.quiet_stages()
    r.click(OCC)
    r.app._apply_manual_close_requests(WALL0)         # the pre-tick pickup saw it ...
    assert r.engine.manual_close_requested == frozenset({OCC})
    r.app.run_once(WALL0)                              # ... and so did the cycle's exit stage
    assert r.engine.passes == [], (
        "the checkpoint offered again, in the same second, a lot the cycle had just offered")


def test_a_click_during_a_cycle_waited_for_the_whole_minute(rig):
    """A click written DURING the tick (after the pre-tick pickup) used to wait for the next cycle's
    pickup: a minute. The checkpoint right after the tick sells it: one pass, after the tick and never
    inside it."""
    r = rig()
    r.quiet_stages()
    r.engine.tick_s = 15.0
    r.engine.during_tick = lambda: r.click(OCC)
    r.app.run_once(WALL0)
    assert len(r.engine.passes) == 1, r.engine.passes
    t_pass = r.engine.passes[0][0]
    assert t_pass == pytest.approx(15.0), (
        f"the pass ran at {t_pass}: right after the 15 s tick is expected, not a cycle later")
    assert r.engine.passed_inside_tick is False, "the pass ran inside the tick"


def test_a_click_after_the_cycles_checkpoint_waited_for_the_cycle_after(rig, lines):
    """A click that lands during the cycle's TAIL is sold right after the cycle (before the gap's
    first poll slice): ``run`` calls the lane once after the cycle, and the trigger in the line says
    so."""
    r = rig()
    r.click(OCC)
    assert r.app._poll_sell_lane("after-cycle") is True
    assert len(r.engine.passes) == 1
    assert any("trigger after-cycle" in m for m in lines), lines

    r2 = rig()
    r2.click(OCC)                                         # written in the cycle's tail
    starts = _run_cycles(r2, 2)
    assert r2.engine.passes[0][0] == 0.0, (
        f"the first pass ran at {r2.engine.passes[0][0]}: before the gap's first poll slice (1.0) "
        f"is expected, from the post-cycle check")
    assert starts[0] == 0.0


# ===================================================== the pass leaves the books as a cycle does
def test_a_lane_sale_started_no_post_exit_trace_and_no_resolution(rig):
    """A close in the lane starts no post-exit trace (the next cycle's ``closed_now`` is empty) and
    resolves no request unless the wrapper does it: the request row stays ``pending`` and a later
    re-buy of the same contract would be sold. The wrapper marks the row ``applied`` with the fill
    price and seeds the trace window once, with no sample."""
    r = rig(close=True)
    request_id = r.click(OCC)

    def write_the_sale_fill() -> None:
        at = r.clock.host_clock()[0] + dt.timedelta(seconds=3)
        cid = _contract_id(r.conn, OCC, "TSLA", at.isoformat())
        r.conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, spread_at_fill, filled_at, "
            "idempotency_key, venue, spread_estimated) VALUES ('lane-sale', ?, -1, 1.5, 0.1, 0.1, "
            "?, 'lane-sale:0', 'webull', 0)", (cid, at.isoformat()))
        r.conn.commit()

    r.engine.on_pass = write_the_sale_fill
    results = r.app._run_sell_lane("poll")
    assert len(results) == 1
    stored = next(q for q in load_requests(r.conn) if q.id == request_id)
    assert stored.status == "applied", f"the lane left the request {stored.status}"
    assert stored.applied_price == pytest.approx(1.5)
    assert OCC in r.app._post_exit_tracked, "a lane close started no post-exit trace"
    assert r.conn.execute("SELECT COUNT(*) FROM post_exit_price_trace WHERE occ_symbol=?",
                          (OCC,)).fetchone()[0] == 0, "the lane sampled the cycle's old book"
    assert r.engine.manual_close_requested == frozenset(), (
        "the engine still holds a request that was resolved")


def test_the_sell_state_had_no_writer(rig):
    """The writer half of the join: after a pass the dashboard state holds ``manual_close_attempts``
    as plain dicts (the page's route never imports the engine) with ``at`` as an ISO string, and
    ``manual_close_fast_lane`` says whether the lane is on and wired."""
    r = rig()
    r.click(OCC)
    r.app._run_sell_lane("poll")
    attempts = r.app.dashboard.manual_close_attempts
    assert set(attempts) == {OCC}
    row = attempts[OCC]
    assert set(row) == {"request_symbol", "phase", "at", "lane", "limit", "words"}, row
    assert row["phase"] == "failed" and row["lane"] is True and row["limit"] is None
    assert dt.datetime.fromisoformat(row["at"]).tzinfo is not None, "`at` is not an aware instant"
    assert r.app.dashboard.manual_close_fast_lane is True
    assert r.app.dashboard.exit_looks == {}

    off = rig(config_extra={"manual_close_fast_lane": False})
    off.app._publish_manual_close_state()
    assert off.app.dashboard.manual_close_fast_lane is False, (
        "the page was told the fast lane is on while the switch is off")


def test_the_cycle_published_the_sell_state_too(rig):
    """The state is also copied after each CYCLE (beside the exit looks), so an attempt the cycle's
    own exit stage made reaches the page, not only a lane pass's."""
    r = rig()
    r.quiet_stages()
    r.engine.manual_close_attempts[OCC] = FakeAttempt(OCC, "sent", WALL0, False, 9.05, "offered")
    r.app.run_once(WALL0)
    assert r.app.dashboard.manual_close_attempts[OCC]["phase"] == "sent"
    assert r.app.dashboard.manual_close_attempts[OCC]["lane"] is False
    assert r.app.dashboard.manual_close_fast_lane is True


def test_the_lane_run_when_the_switch_was_not_exactly_true(rig):
    """``manual_close_fast_lane`` is judged by exact boolean, as the pin is: ``1``, ``"true"`` and a
    missing key are off."""
    for value in (1, "true", "True", None, 0, "", [True]):
        r = rig(config_extra={"manual_close_fast_lane": value})
        assert r.app._fast_lane_wired() is False, repr(value)
    r = rig(config_extra={"manual_close_enabled": 1})
    assert r.app._fast_lane_wired() is False
    r = rig()
    assert r.app._fast_lane_wired() is True


def test_the_prod_profile_ran_the_fast_lane(rig):
    """The app wires no lane for a prod profile whatever the switch says, installs no hook on the
    engine, tells the page ``False``, and the idle wait is the plain one."""
    r = rig(config_extra={"profile": "prod"})
    assert r.app._fast_lane_wired() is False and r.app._lane_poll_on() is False
    r.app._wire_manual_close_lane()
    assert r.engine.manual_close_refresh is None
    assert r.app.dashboard.manual_close_fast_lane is False
    r.click(OCC)
    assert r.app._gap_wait(30.0) is False
    assert r.engine.passes == [] and r.wake.waits == [30.0]


def test_a_reporting_process_ran_the_fast_lane(rig):
    r = rig()
    r.app.read_only = True
    assert r.app._fast_lane_wired() is False


def test_the_lane_ran_with_the_read_in_shadow_or_off_mode(rig):
    """The pass prices off the held read: in ``shadow`` the read decides nothing and in ``off`` there
    is none, so there is no lane (the engine refuses too; this is the app's own lock)."""
    for mode in ("shadow", "off", "Act", "", None):
        r = rig(mode=mode)
        assert r.app._fast_lane_wired() is False, repr(mode)
    r = rig()
    r.engine.held_reads = None
    assert r.app._fast_lane_wired() is False
    r = rig()
    r.engine.run_requested_exits = None             # an engine with no exit-only pass
    assert r.app._fast_lane_wired() is False, "the lane was wired to an engine with no pass"


def test_the_engine_hook_was_never_set(rig):
    """T0: the engine's re-read hook is set at boot when the lane is wired (and only then), and it
    picks up a request written after the pre-tick pickup."""
    r = rig()
    assert r.engine.manual_close_refresh is None
    r.app._wire_manual_close_lane()
    assert r.engine.manual_close_refresh is not None
    assert r.app.dashboard.manual_close_fast_lane is True
    r.click(OCC)
    assert r.engine.manual_close_requested == frozenset()
    r.engine.manual_close_refresh()
    assert r.engine.manual_close_requested == frozenset({OCC})
    off = rig(config_extra={"manual_close_fast_lane": False})
    off.engine.manual_close_refresh = lambda: None
    off.app._wire_manual_close_lane()
    assert off.engine.manual_close_refresh is None, "a switched-off lane left the hook installed"


def test_the_refresh_hook_shouted_every_second(rig, lines):
    """The quiet pickup logs the "handed to the exit stage" line when the set CHANGES, not at every
    call: a lot waiting for its sale is not announced once a second."""
    r = rig()
    r.click(OCC)
    for _ in range(3):
        r.app._apply_manual_close_requests(WALL0, quiet=True)
    assert len([m for m in lines if "handed to the exit stage" in m]) == 1, lines
    r.app._apply_manual_close_requests(WALL0)             # the cycle's own call stays loud
    assert len([m for m in lines if "handed to the exit stage" in m]) == 2


# ============================================================ the timing line (pinned)
LANE_LINE = re.compile(
    r"manual close lane: (?P<occ>\S+) click (?P<click>\d\d:\d\d:\d\d\.\d{3}), "
    r"seen (?P<seen>[+-]\d+\.\ds|unknown), "
    r"(?:reconcile (?P<rec>[+-]\d+\.\d)s \(ran\)|reconcile skipped), "
    r"read (?:(?P<read>[+-]\d+\.\d)s|none) \((?P<n>\d+) requests?, (?P<note>.*?)\), "
    r"order (?:(?P<order>[+-]\d+\.\d)s|none), "
    r"outcome (?P<outcome>closed|sent|failed): (?P<words>.*), "
    r"trigger (?P<trigger>poll|checkpoint|after-cycle)$")


def _matches(line: str) -> re.Match:
    m = LANE_LINE.match(line)
    assert m is not None, f"the lane line no longer matches the monitor's pattern: {line!r}"
    return m


def test_the_lane_log_line_no_longer_matches_the_monitor():
    """The line is read by Friday's measurement (the click-to-order p50 and max): pin its format."""
    click = dt.datetime(2026, 11, 20, 15, 30, 29, 450000, tzinfo=dt.UTC)       # 10:30:29.450 ET

    def at(s: float) -> dt.datetime:
        return click + dt.timedelta(seconds=s)

    full = FakeExitResult(OCC, "closed", "filled at 9.05", 9.05, True, at(3.1), 1, "ok", at(3.7),
                          at(5.6))
    line = _lane_line(full, requested_at=click, seen_at=at(0.4), trigger="poll")
    m = _matches(line)
    assert m["occ"] == OCC and m["click"] == "10:30:29.450" and m["seen"] == "+0.4s"
    assert m["rec"] == "+3.1" and m["read"] == "+3.7" and m["n"] == "1" and m["note"] == "ok"
    assert m["order"] == "+5.6" and m["outcome"] == "closed" and m["trigger"] == "poll"
    assert m["words"] == "filled at 9.05"

    skipped = FakeExitResult(OCC, "failed", "no fresh read: the next cycle sells it", None, False,
                             None, 0, "skipped: breaker open (25s)", None, None)
    line2 = _lane_line(skipped, requested_at=click, seen_at=at(0.4), trigger="checkpoint")
    m2 = _matches(line2)
    assert "reconcile skipped" in line2 and m2["read"] is None and m2["n"] == "0"
    assert m2["order"] is None and m2["note"] == "skipped: breaker open (25s)"
    assert m2["trigger"] == "checkpoint"
    assert "+0.0s" not in line2, "a step that did not happen was printed as zero seconds"

    unknown = _lane_line(skipped, requested_at=None, seen_at=None, trigger="after-cycle")
    assert "click unknown" in unknown and "seen unknown" in unknown, unknown
    long_words = _lane_line(dataclasses.replace(full, words="x" * 500), requested_at=click,
                            seen_at=at(0.1), trigger="poll")
    assert len(_matches(long_words)["words"]) <= app_module.LANE_WORDS_MAX
    assert "\n" not in _lane_line(dataclasses.replace(full, words="a\nb"), requested_at=click,
                                  seen_at=at(0.1), trigger="poll")


def test_the_lane_wrote_no_line_for_a_pass(rig, lines):
    """One timing line per lot per pass, at INFO, built from the engine's result."""
    r = rig()
    r.click(OCC)
    r.app._run_sell_lane("poll")
    mine = [m for m in lines if m.startswith("manual close lane:")]
    assert len(mine) == 1, lines
    _matches(mine[0])


# ===================================================== not a second path to trading (AST)
def test_the_fast_lane_built_a_second_order_path():
    """The app's half of the lane has no order code: no ``submit`` call, no ``OrderIntent``, no broker
    import or attribute. The one order call is ``Engine._run_exits``'s ``broker.submit``."""
    names = ("_run_sell_lane", "_poll_sell_lane", "_sell_lane_checkpoint", "_gap_wait",
             "_lane_candidates", "_manual_close_refresh", "_publish_manual_close_state",
             "_wire_manual_close_lane", "_fast_lane_wired", "_lane_poll_on")
    for name in names:
        tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(Application, name))))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr not in ("submit", "broker", "place_order"), (name, node.attr)
            if isinstance(node, ast.Name):
                assert node.id not in ("OrderIntent", "broker"), (name, node.id)
            assert not isinstance(node, (ast.Import, ast.ImportFrom)), (name, "an import")


def test_the_lane_set_the_wake_event_in_its_source():
    """``_wake`` is waited on by the lane's methods and never set or cleared by them."""
    for name in ("_run_sell_lane", "_poll_sell_lane", "_sell_lane_checkpoint", "_gap_wait"):
        src = inspect.getsource(getattr(Application, name))
        assert "_wake.set" not in src and "_wake.clear" not in src, name


def test_a_stray_wait_bypassed_the_poll():
    """The three idle-wait sites call ``_gap_wait`` and nothing else waits on the event in the gap:
    a stray ``self._wake.wait`` would bypass the poll."""
    for name in ("_watch_until", "_watch_period", "run"):
        src = inspect.getsource(getattr(Application, name))
        assert "self._wake.wait" not in src and "self._gap_wait(" in src, name
    waits = []
    for fn in (Application._gap_wait, Application._gap_wait_lane):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        waits += [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                  and ast.unparse(n.func) == "self._wake.wait"]
    # the plain wait, the clock-fault fallback (L11), the fallback when the lane turns off mid-wait, and
    # the slice
    assert len(waits) == 4


# ======================================================= L1: the poll never waits on the shared lock
def _hold_write_lock(seconds: float, released: list[float] | None = None) -> threading.Thread:
    """A second thread (a page poll on the shared connection) holds the process-wide write lock.
    ``released`` (a list) receives ``time.monotonic()`` taken just as the lock is let go."""
    from tbot.storage.db import write_lock

    taken = threading.Event()

    def hold() -> None:
        with write_lock():
            taken.set()
            time.sleep(seconds)
            if released is not None:
                released.append(time.monotonic())

    thread = threading.Thread(target=hold, daemon=True)
    thread.start()
    assert taken.wait(2.0)
    return thread


def test_a_page_read_holding_the_write_lock_stretched_the_idle_gap(rig, monkeypatch):
    """L1 (review, 20 Nov 2026): the 1 s poll took the process-wide ``write_lock()`` with an unbounded
    wait on the loop thread, so a page panel holding it for 2.5 s across the cycle deadline made
    ``_gap_wait(3.0)`` return after 5.11 s (3.01 s with the lane off): the next cycle, and every held
    lot's exit check, started about 2 s late. The poll now waits at most ``LANE_LOCK_WAIT_S`` for the
    lock, skips that poll when it cannot have it, and the gap ends at its own deadline. Real clock and
    a real event, scaled down (a 0.2 s slice, a 0.6 s gap, a lock held 1.5 s)."""
    monkeypatch.setattr(app_module, "LANE_POLL_S", 0.2)
    r = rig()
    r.app._wake = threading.Event()
    r.app._lane_clock = lambda: (WALL0, time.monotonic())      # real seconds, an in-session wall
    r.click(OCC)
    holder = _hold_write_lock(1.5)
    t0 = time.monotonic()
    assert r.app._gap_wait(0.6) is False
    elapsed = time.monotonic() - t0
    holder.join(3.0)
    assert elapsed < 0.6 + 0.3, (
        f"the gap took {elapsed:.2f} s for a 0.6 s wait: a poll waited for the lock another thread "
        f"held")
    assert r.engine.passes == [], "a pass started while another thread held the lock"


def test_a_poll_that_missed_the_lock_was_not_retried_a_second_later(rig, monkeypatch):
    """The skipped poll is only skipped: with the lock free again the next slice's poll sells.

    N-3 (verifier, 20 Nov 2026): the first version held the lock 0.45 s, shorter than one slice plus the
    0.2 s bound, so no poll was ever missed and two mutants survived: (a) after one miss the lane never
    polls again, (b) a 5 s lock bound instead of 0.2 s. The lock is now held 2.5 s, long enough that
    several polls MISS (counted through the bounded-lock helper, each waiting no longer than the bound);
    the pass starts within about 1.2 s after the release and not before it; the gap still ends on its
    deadline."""
    import contextlib

    monkeypatch.setattr(app_module, "LANE_POLL_S", 0.2)
    r = rig()
    r.app._wake = threading.Event()
    r.app._lane_clock = lambda: (WALL0, time.monotonic())
    r.click(OCC)
    outcomes: list[tuple[bool, float]] = []           # (lock got, seconds the attempt took)
    real = app_module._bounded_write_lock

    @contextlib.contextmanager
    def counted(wait_s):
        t = time.monotonic()
        with real(wait_s) as got:
            outcomes.append((got, time.monotonic() - t))
            yield got

    monkeypatch.setattr(app_module, "_bounded_write_lock", counted)
    started: list[float] = []
    r.engine.on_pass = lambda: started.append(time.monotonic())
    released: list[float] = []
    r.engine.close = True                              # the sale closes the lot: one pass only
    holder = _hold_write_lock(2.5, released)
    t0 = time.monotonic()
    assert r.app._gap_wait(5.0, cycle_deadline=t0 + 100.0) is False
    elapsed = time.monotonic() - t0
    holder.join(3.0)
    misses = [d for got, d in outcomes if not got]
    assert len(misses) >= 2, f"the poll missed the lock {len(misses)} times: {outcomes}"
    assert all(d < app_module.LANE_LOCK_WAIT_S + 0.15 for d in misses), (
        f"a poll waited {max(misses):.2f} s for the lock: the bound is {app_module.LANE_LOCK_WAIT_S} s")
    assert len(started) == 1 and released, (started, released)
    assert started[0] >= released[0] - 0.01, "a pass started while the lock was still held"
    assert started[0] - released[0] <= 1.2, (
        f"the pass started {started[0] - released[0]:.2f} s after the release: the lane stopped polling "
        f"after a miss")
    assert elapsed < 5.0 + 0.4, f"the gap took {elapsed:.2f} s for a 5 s wait"


def test_the_pass_read_the_table_while_another_thread_held_the_lock(rig):
    """``_run_sell_lane`` reads the table and picks the requests up under the same bounded lock: with
    the lock held elsewhere it returns at once with no pass, and says nothing is wrong."""
    r = rig()
    r.click(OCC)
    holder = _hold_write_lock(1.0)
    t0 = time.monotonic()
    assert r.app._run_sell_lane("poll") == []
    assert time.monotonic() - t0 < app_module.LANE_LOCK_WAIT_S + 0.3
    holder.join(3.0)
    assert r.engine.passes == []


# ================================================================ L10: a pass needs room
def test_a_click_in_the_last_seconds_delayed_every_other_lots_exit_check(rig):
    """L10 (review, 20 Nov 2026): a request that arrived in the last seconds of the gap got a 5 to 16 s
    pass that pushed the next cycle (and every other lot's stop and target check) back by that long,
    although the next cycle's own exit stage sells the lot at its start. A gap pass now needs
    ``LANE_MIN_ROOM_S`` before the cycle's deadline: a click 5 s before it starts no pass and the next
    cycle starts on time; a click 15 s before it still gets one."""
    r = rig(close=True)
    r.click_at(55.0)
    starts = _run_cycles(r, 2)
    assert r.engine.passes == [], f"a pass started 5 s before the deadline: {r.engine.passes}"
    assert starts[1] == pytest.approx(60.0, abs=1.0), starts

    r2 = rig(close=True)
    r2.click_at(45.0)
    _run_cycles(r2, 2)
    assert len(r2.engine.passes) == 1, "a click 15 s before the deadline got no pass"


def test_a_click_in_the_watch_gaps_last_seconds_started_a_pass(rig):
    """The same inside the held-position watch's gap, where each ``_gap_wait`` is only one tick long:
    the room is the CYCLE's, not the tick's (a room taken from the tick's own wait would refuse every
    pass in watch mode)."""
    r = rig(with_watch=True, close=True)
    r.clock.t = 10.0
    r.click_at(54.0)
    r.app._watch_until(60.0)
    assert r.engine.passes == [], r.engine.passes
    assert r.clock.t == pytest.approx(60.0, abs=0.01)

    r2 = rig(with_watch=True, close=True)
    r2.clock.t = 10.0
    r2.click_at(30.0)
    r2.app._watch_until(60.0)
    assert len(r2.engine.passes) == 1, "the watch's gap sold nothing 30 s before the deadline"


def test_the_checkpoint_ran_a_pass_with_the_cycle_already_over(rig):
    """The checkpoint after a tick that ended at 55 of 60 s starts no pass (it would delay the tail and
    the next cycle); the cycle's own exit stage sells at the next cycle's start. A 20 s tick still does."""
    for tick_s, expect in ((55.0, 0), (20.0, 1)):
        r = rig(close=True)
        r.quiet_stages()
        monkey_clock = r.clock
        r.engine.tick_s = tick_s
        r.engine.during_tick = lambda rr=r: rr.click(OCC)
        r.app._tail_room_s = lambda started, c=monkey_clock: 60.0 - c.t - app_module.TAIL_RESERVE_S
        r.app.run_once(WALL0)
        assert len(r.engine.passes) == expect, (tick_s, r.engine.passes)


def test_the_post_cycle_check_ran_a_pass_with_no_room(rig):
    """``poll`` and ``after-cycle`` take the cycle's seconds left as ``room_s``; under
    ``LANE_MIN_ROOM_S`` nothing starts, over it a pass does. ``run`` passes the room to its own check."""
    r = rig()
    r.click(OCC)
    assert r.app._poll_sell_lane("after-cycle", room_s=LANE_MIN_ROOM_S - 0.5) is False
    assert r.engine.passes == []
    assert r.app._poll_sell_lane("after-cycle", room_s=LANE_MIN_ROOM_S + 0.5) is True
    assert re.search(r'_poll_sell_lane\(\s*"after-cycle",\s*room_s=', inspect.getsource(Application.run))


def test_a_declined_pass_was_said_every_second(rig, lines):
    """A request left to the cycle for lack of room is said ONCE per request and cycle, not on every
    one-second poll (the 56,669-warnings pattern)."""
    r = rig()
    r.click(OCC)
    for _ in range(5):
        assert r.app._poll_sell_lane("poll", room_s=3.0) is False
    said = [m for m in lines if "left to the cycle" in m]
    assert len(said) == 1, lines
    assert OCC in said[0] and "3" in said[0]


def test_the_room_margin_is_a_stated_constant():
    """8 s: a typical pass is 5 to 7 s (the brief's estimate); the slow case (about 16 s) can still
    overrun by about 8 s, which is the bound this puts on the lateness."""
    assert LANE_MIN_ROOM_S == 8.0


def test_the_last_slice_polled_the_table_at_the_deadline(rig):
    """A poll right at the deadline can sell nothing (the room rule refuses it) and could still wait
    for the lock: ``_gap_wait`` makes no poll once the deadline is reached. A 3 s wait polls twice
    (after the first and the second slice), not three times."""
    r = rig()
    polls: list[float] = []
    r.app._poll_sell_lane = lambda trigger, **kw: polls.append(r.clock.t)    # type: ignore
    assert r.app._gap_wait(3.0) is False
    assert polls == [1.0, 2.0], polls


# ============================================================= L2: nothing runs a pass inside the tick
def test_the_engine_hook_ran_a_pass_inside_the_tick(rig):
    """L2 (review, 20 Nov 2026): the engine calls ``manual_close_refresh`` from INSIDE ``tick`` (the top of
    its exit stage). A later edit that made the hook, or any helper reached from the tick, run a pass
    would make the exit stage recurse into itself, and the suite stayed green because the fake tick never
    called the hook. The fake tick now calls it: it picks the request up (``manual_close_requested``) and
    runs no pass."""
    r = rig()
    r.quiet_stages()
    r.app._wire_manual_close_lane()
    assert r.engine.manual_close_refresh is not None
    r.engine.during_tick = lambda: r.click(OCC)
    r.app.run_once(WALL0)
    assert r.engine.hook_calls == 1, "the fake tick never called the engine's hook"
    assert r.engine.passed_inside_tick is False, "a pass ran inside the tick"
    assert r.engine.passes == [], (
        "the checkpoint offered a lot the cycle's own exit stage had just been handed by the hook")
    assert r.engine.manual_close_requested == frozenset({OCC}), "the hook did not pick the click up"


def test_the_pass_was_called_with_a_naive_or_stale_now(rig):
    """The pass is handed an aware, current instant: ``run_requested_exits`` judges every read's age
    against it, and a naive datetime is an error. The fake engine collects a bad ``now``; the fixture
    teardown fails on any."""
    r = rig()
    r.click(OCC)
    r.clock.t = 7.0
    assert r.app._run_sell_lane("poll")
    assert r.engine.now_errors == []
    # the check itself works: a stale or naive instant is collected
    r.engine.run_requested_exits(dt.datetime(2026, 1, 1), [OCC])
    r.engine.run_requested_exits(WALL0 - dt.timedelta(hours=1), [OCC])
    assert len(r.engine.now_errors) == 2
    r.engine.now_errors.clear()                            # these two were on purpose


# =================================================================== L3: the last slice is trimmed
def test_the_last_idle_slice_overshot_a_fractional_deadline(rig):
    """L3 (review, 20 Nov 2026): every deadline in the tests was a whole number of seconds, so an untrimmed
    last slice (``wait(LANE_POLL_S)`` instead of ``wait(min(LANE_POLL_S, remaining))``) landed on it and
    the mutant survived. The real cycle's remainder is never whole (``interval - elapsed``): with 59.37 s
    to wait the last slice is 0.37 s, and the wait ends at the deadline, not up to a second after it."""
    r = rig()
    assert r.app._lane_poll_on() is True
    assert r.app._gap_wait(59.37) is False
    assert r.clock.t == pytest.approx(59.37, abs=0.005), (
        f"the idle wait ended at {r.clock.t}: the last slice was not trimmed to the remainder")
    assert r.wake.waits[-1] == pytest.approx(0.37, abs=0.005), r.wake.waits[-3:]
    assert max(r.wake.waits) <= LANE_POLL_S + 1e-9


# ================================================== L9: a cycle made late by a gap pass says so
def test_a_gap_pass_made_the_next_cycle_late_and_nothing_said_so(rig, lines):
    """L9 (review, 20 Nov 2026): the ``cycle_late:`` line measures the duration of ``run_once``, so a
    cycle that STARTS late because a Sell pass ran past the deadline wrote nothing (its own duration was
    normal) and N2 could not explain it. A pass that started 9 s before the deadline and ran 12 s now
    gives the late cycle one WARNING that names the pass: the trigger, the symbol and its seconds."""
    r = rig(pass_s=12.0, close=True)
    r.click_at(51.0)
    starts = _run_cycles(r, 2)
    assert starts[1] == pytest.approx(63.0, abs=0.5), starts
    late = [m for m in lines if m.startswith("cycle_late:") and "Sell-lane pass" in m]
    assert len(late) == 1, lines
    text = late[0]
    assert "started 3.0 s late" in text or "started 3.1 s late" in text or "started 2.9 s late" in text, text
    assert "poll" in text and OCC in text and "12.0 s" in text, text


def test_a_gap_pass_inside_the_gap_wrote_a_late_line(rig, lines):
    """A pass that ends before the deadline makes nothing late: no line. A late cycle with no pass is
    N2's own business (the duration line), not this one."""
    r = rig(pass_s=5.0, close=True)
    r.click_at(20.0)
    _run_cycles(r, 2)
    assert not [m for m in lines if "Sell-lane pass" in m], lines
    assert len(r.engine.passes) == 1


def test_a_checkpoint_pass_is_a_step_of_the_cycle_not_a_gap_pass(rig, lines):
    """The checkpoint runs inside ``run_once``: N2's step timer already names it (``sell_lane``), so it
    is not counted as a gap pass and does not write the gap line."""
    r = rig(close=True)
    r.quiet_stages()
    r.engine.during_tick = lambda: r.click(OCC)
    r.app.run_once(WALL0)
    assert len(r.engine.passes) == 1
    assert r.app._lane_gap_passes == [], "a checkpoint pass was counted as a gap pass"
    assert any(step[0] == "sell_lane" for step in r.app.last_cycle_steps)


# ================================================================ L5: exactly the paper profile
def test_the_app_gate_let_a_profile_that_was_not_paper_run_the_lane(rig):
    """L5 (review, 20 Nov 2026): the app's gate excluded only ``profile == "prod"`` while the engine
    requires exactly ``"paper"``. A profile that is neither (missing, misspelt, a different case) would
    have told the page the lane is on and polled every second while the engine refused every pass. The
    app now asks the engine's question: exactly ``"paper"``."""
    for profile in (None, "", "papr", "Paper", "PAPER", " paper", "paper ", "staging", 0, ["paper"]):
        r = rig(config_extra={"profile": profile})
        assert r.app._fast_lane_wired() is False, repr(profile)
        assert r.app._lane_poll_on() is False, repr(profile)
        r.app._publish_manual_close_state()
        assert r.app.dashboard.manual_close_fast_lane is False, repr(profile)
        r.click(OCC)
        assert r.app._gap_wait(5.0) is False
        assert r.engine.passes == [], repr(profile)
    missing = rig()
    del missing.app.config["profile"]
    assert missing.app._fast_lane_wired() is False
    assert rig(config_extra={"profile": "paper"}).app._fast_lane_wired() is True


# ============================================================ L11: a clock fault and the stop comment
def test_a_clock_that_failed_ended_the_run_loop(rig):
    """L11 (review, 20 Nov 2026): ``_gap_wait`` read its clock without a guard and ``run`` has no ``try``
    around the idle wait, so a clock that raised (it does not, today) would have ended the loop and handed
    a restart to the supervisor; the ``Event.wait`` it replaced could not raise. A clock that fails during
    the lane's wait now falls back to one plain wait of what was left, and nothing is raised."""
    r = rig()
    reads = {"n": 0}
    good = r.clock.host_clock

    def flaky():
        reads["n"] += 1
        if reads["n"] > 6:
            raise RuntimeError("the host clock fell over")
        return good()

    r.app._lane_clock = flaky
    assert r.app._gap_wait(30.0) is False                  # must not raise
    assert reads["n"] > 6, "the clock was never made to fail inside the wait"
    assert r.wake.sets == 0

    broken = rig()
    broken.app._lane_clock = lambda: 1 / 0
    assert broken.app._gap_wait(12.0) is False
    assert broken.wake.waits == [12.0], broken.wake.waits   # the plain wait: one call, the same argument


def test_the_stop_join_comment_still_said_the_gap_cannot_hold_a_stop():
    """``SERVE_STOP_JOIN_S``'s comment said the wait between cycles is interruptible, "so this is only
    ever spent on a cycle that is actually running". A Sell pass in the idle gap is not interruptible
    (typical 5 to 7 s, worst about 16 s): a stop during one can reach the join timeout. The comment says so."""
    doc = inspect.getsource(app_module).split("SERVE_STOP_JOIN_S = 15.0", 1)[1].split("\n\n\n", 1)[0]
    assert "Sell-lane pass" in doc and "not interruptible" in doc, doc


# ========================================================================== L6: the wording of the cost
def test_the_poll_was_called_an_indexed_read():
    """L6 (review, 20 Nov 2026): ``EXPLAIN QUERY PLAN`` shows ``SCAN manual_close_request`` for the poll's
    ``WHERE status = ?`` (the partial unique index is on ``occ_symbol WHERE status='pending'`` and cannot
    serve it) and ``table_present`` scans ``sqlite_master``. The table has one row per click and stays
    tiny, so the cost is small, but the text must not say "indexed". It says what the read is."""
    for fn in (Application._poll_sell_lane, Application._run_sell_lane):
        assert "indexed" not in (inspect.getdoc(fn) or ""), fn.__name__
    doc = inspect.getdoc(Application._poll_sell_lane) or ""
    assert "scan" in doc and "small" in doc, doc
    # the claim is true: the plan really scans (a table that grew a usable index would make this text stale)
    import tempfile
    from pathlib import Path

    from tbot.storage.db import connect, migrate

    with tempfile.TemporaryDirectory() as d:
        conn = connect(Path(d) / "t.sqlite3")
        migrate(conn)
        plan = " ".join(str(r[-1]) for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT id, occ_symbol FROM manual_close_request WHERE status = ?",
            ("pending",)))
        conn.close()
    assert "SCAN" in plan.upper(), plan
