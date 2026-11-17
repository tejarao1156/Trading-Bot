"""HELD-WATCH-A, the idle sub-loop: what the loop does with the gap between two cycles.

``Application.run`` used to end every cycle with one ``self._wake.wait``. While a lot is held the
gap is now spent reading the held contracts (``_watch_until`` / ``_watch_tick``), single-threaded,
publishing what it reads and placing nothing. Every test is named after a way that could have gone
wrong, and none of them waits in real time: the wake event and the clocks are fakes.

The ENGINE and BROKER below are strict stand-ins: any attribute the watch reaches for beyond the
book and the venue's name raises, so "the watch placed no order and called no engine method" is
asserted by the object itself.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import time
from pathlib import Path

import pytest

from tbot.app import (
    WATCH_MAX_FAILURES_IN_A_ROW,
    WATCH_REQUEST_WORST_S,
    WATCH_STOP_BEFORE_CYCLE_S,
    Application,
    HeldWatch,
)
from tbot.broker.base import Fill
from tbot.data.chain import OptionQuote
from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S, StockPrint, WatchRefresh
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tbot.storage.held_watch import HeldWatchRecorder
from tbot.web.api import DashboardState


@pytest.fixture(autouse=True)
def _no_signal_handlers(monkeypatch):
    """``Application.run`` installs SIGINT/SIGTERM handlers on the main thread; a test must not
    leave the runner's own handlers replaced."""
    import tbot.app as app_module

    monkeypatch.setattr(app_module.signal, "signal", lambda *a, **k: None)


OCC = "TSLA261016C00360000"
OCC2 = "TSLA261016P00340000"
WALL0 = dt.datetime(2026, 10, 13, 14, 0, 0, tzinfo=dt.UTC)


# ---------------------------------------------------------------- the fakes
class Clock:
    """Both clocks, moved only by a wait. ``hidden`` is time the wall clock sees and the
    monotonic one does not: a host asleep. ``base`` is the wall clock at ``t = 0``."""

    def __init__(self, base: dt.datetime = WALL0) -> None:
        self.t = 0.0
        self.hidden = 0.0
        self.base = base

    def host_clock(self):
        return self.base + dt.timedelta(seconds=self.t + self.hidden), self.t


class Wake:
    """``threading.Event`` for a test: ``wait`` moves the fake clock instead of sleeping."""

    def __init__(self, clock: Clock, *, set_on_wait: int | None = None,
                 sleep_on_wait: tuple[int, float] | None = None) -> None:
        self.clock = clock
        self.flag = False
        self.waits: list[float] = []
        self.set_on_wait = set_on_wait
        self.sleep_on_wait = sleep_on_wait
        self.on_wake = None                         # what a real stop request also does

    def wait(self, timeout=None) -> bool:
        self.waits.append(float(timeout or 0.0))
        if self.flag:
            return True
        self.clock.t += float(timeout or 0.0)
        n = len(self.waits)
        if self.sleep_on_wait is not None and n == self.sleep_on_wait[0]:
            self.clock.hidden += self.sleep_on_wait[1]
        if self.set_on_wait is not None and n == self.set_on_wait:
            self.flag = True
            if self.on_wake is not None:
                self.on_wake()
            return True
        return False

    def set(self) -> None:
        self.flag = True

    def clear(self) -> None:
        self.flag = False

    def is_set(self) -> bool:
        return self.flag


class StrictBroker:
    venue = "webull"

    def __getattr__(self, name):                    # pragma: no cover - the failure is the test
        raise AssertionError(f"the watch reached for broker.{name}: no order path may be touched")


class StrictEngine:
    def __init__(self, portfolio: Portfolio) -> None:
        self.portfolio = portfolio
        self.broker = StrictBroker()

    def __getattr__(self, name):                    # pragma: no cover - the failure is the test
        raise AssertionError(f"the watch reached for engine.{name}: it may only read the book")


def _quote(occ: str, bid: float, ask: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=dt.date(2026, 10, 16), right="C" if "C0" in occ else "P",
        strike=360.0, bid=bid, ask=ask, bid_size=3.0, ask_size=4.0, last=1.0, volume=10.0,
        open_interest=100.0, iv=0.5, delta=0.4, gamma=0.01, theta=-0.05, vega=0.05)


@dataclasses.dataclass
class Answer:
    quote: OptionQuote
    quote_time: dt.datetime | None
    delay_minutes: float | None = None


class Builder:
    """The part of ``WebullChainBuilder`` the loop uses: ``hold_reason`` and ``refresh``."""

    def __init__(self, clock: Clock, *, bid=1.00, ask=1.10, raises: Exception | None = None,
                 hold: str | None = None, answers=None, skipped: str | None = None) -> None:
        self.clock = clock
        self.bid, self.ask = bid, ask
        self.raises = raises
        self.hold = hold
        self.answers = answers
        self.skipped = skipped
        self.calls: list[tuple] = []
        self.kwargs: list[dict] = []

    def hold_reason(self):
        return self.hold

    def refresh(self, symbols, wall_now, *, purpose="held", with_stock=True, **kw):
        self.calls.append((list(symbols), wall_now, purpose))
        self.kwargs.append(kw)
        if self.raises is not None:
            raise self.raises
        if self.skipped is not None:
            return WatchRefresh(
                asked_at=wall_now, received_at=None, answers={}, stock=None, option_requests=0,
                stock_requests=0, skipped=self.skipped, window_used=40, window_cap=48,
                k_last=34, watch_in_window=0, share=6)
        stamp = wall_now - dt.timedelta(seconds=2)
        answers = (self.answers if self.answers is not None else
                   {s: Answer(_quote(s, self.bid, self.ask), stamp) for s in symbols})
        return WatchRefresh(
            asked_at=wall_now, received_at=wall_now, answers=answers,
            stock=StockPrint(price=351.25, bid=351.2, ask=351.3, quote_time=stamp),
            option_requests=1, stock_requests=1, skipped=None, window_used=30, window_cap=48,
            k_last=21, watch_in_window=len(self.calls), share=12)


def _app(clock: Clock, builder: Builder | None, *, held=(OCC,), mode: str = "publish",
         seconds: float = 5.0, recorder=None, wake: Wake | None = None,
         with_watch: bool = True) -> Application:
    pf = Portfolio(starting_cash=5000.0)
    for occ in held:
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.1, filled_at=WALL0,
                           spread_at_fill=0.1, venue="webull"))
    state = DashboardState(config={"symbol": "TSLA", "capital": 5000.0, "cycle_seconds": 60},
                           portfolio=pf)
    app = Application(config={"cycle_seconds": 60.0, "host_sleep_gap_s": 20.0},
                      engine=StrictEngine(pf), fetcher=None, registry=None, dashboard=state)
    if with_watch:
        app.held_watch = HeldWatch(
            builder=builder, mode=mode, seconds=seconds, max_requests_per_60s=12,
            suspend_warm=True, recorder=recorder, host_clock=clock.host_clock)
    app._wake = wake if wake is not None else Wake(clock)
    return app


def _cycle() -> CycleResult:
    return CycleResult(at=WALL0, level=Level.L4_FULL, market_open=True, news_items=0,
                       clusters=0, candidates=0)


# ============================================================ a cycle is running
def test_the_watch_ran_while_a_cycle_was_running():
    """The mistake: a tick from inside a cycle races the engine for the venue's request window
    and for state the cycle is mid-way through. The sub-loop only runs between cycles, so the
    structural guard is what is tested: ``run`` marks the cycle, and a tick reached from inside
    ``run_once`` asks nothing."""
    clock = Clock()
    builder = Builder(clock)
    app = _app(clock, builder)
    seen: list[object] = []

    def run_once(now=None):
        seen.append(app._cycle_running)
        seen.append(app._watch_tick())              # reached from INSIDE the cycle
        app.request_stop()
        return _cycle()

    app.run_once = run_once                         # type: ignore[method-assign]
    app.run(max_cycles=None)
    assert seen == [True, False], seen
    assert builder.calls == [], "the watch asked the venue from inside a cycle"
    assert app._cycle_running is False, "the cycle marker was left standing"

    # Between cycles the very same call is allowed to ask.
    assert app._watch_tick() is True
    assert len(builder.calls) == 1


def test_the_cycle_marker_survived_a_cycle_that_raised():
    """A cycle that raises must not leave the marker standing, or the watch would be dead for
    the rest of the process on the first bad cycle."""
    clock = Clock()
    app = _app(clock, Builder(clock))
    state = {"n": 0}

    def run_once(now=None):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("a bad cycle")
        app.request_stop()
        return _cycle()

    app.run_once = run_once                         # type: ignore[method-assign]
    app.run(max_cycles=None)
    assert state["n"] == 2 and app._cycle_running is False


# ====================================================== a failure stays inside
def test_a_watch_failure_raised_out_of_the_loop():
    """The mistake: a bug in a read-only convenience taking down the loop that trades. Every tick
    raises; nothing escapes, three in a row stop the watch for the rest of the gap, the rest of
    the gap is the plain wait, and the next cycle still starts on time."""
    clock = Clock()
    builder = Builder(clock, raises=RuntimeError("the reader blew up"))
    app = _app(clock, builder)
    app._watch_until(60.0)                          # must not raise
    assert len(builder.calls) == WATCH_MAX_FAILURES_IN_A_ROW
    assert clock.t == pytest.approx(60.0), (
        f"the gap ended at {clock.t}, not at the cycle's deadline: the cadence moved")
    reading = app.dashboard.watch
    assert reading is not None and reading.state == "stopped", reading
    assert reading.failures == WATCH_MAX_FAILURES_IN_A_ROW
    assert "raised" in reading.reason

    # And through `run`: two cycles still happen, the second one on a fresh failure count.
    clock2 = Clock()
    builder2 = Builder(clock2, raises=ValueError("again"))
    app2 = _app(clock2, builder2)
    cycles: list[int] = []

    def run_once(now=None):
        cycles.append(len(cycles) + 1)
        if len(cycles) == 3:
            app2.request_stop()
        return _cycle()

    app2.run_once = run_once                        # type: ignore[method-assign]
    app2.run(max_cycles=None)
    assert cycles == [1, 2, 3], "a failing watch cost the loop a cycle"


def test_a_watch_failure_was_logged_every_tick(caplog):
    """A failing watch must be said, once a minute, not 12 times a minute (CLAUDE.md: the
    56,669-warnings pattern)."""
    clock = Clock()
    app = _app(clock, Builder(clock, raises=RuntimeError("x")))
    with caplog.at_level(logging.DEBUG, logger="tbot"):
        app._watch_until(600.0)
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING
              and "held watch" in r.getMessage()]
    assert len(warned) == 1, [r.getMessage() for r in warned]


# ===================================================== the cadence is the loop's
def test_the_gap_was_not_the_cycle_s_to_spend(tmp_path: Path):
    """The watch ticks every ``seconds``, stops ``WATCH_STOP_BEFORE_CYCLE_S`` before the deadline
    and then waits out what is left: the cycle starts when it always did."""
    clock = Clock()
    builder = Builder(clock)
    wake = Wake(clock)
    app = _app(clock, builder, wake=wake)
    clock.t = 10.0                                  # the cycle took ten seconds
    app._watch_until(60.0)
    assert clock.t == pytest.approx(60.0), "the next cycle would have started off its time"
    n_ticks = len(builder.calls)
    assert n_ticks == 8, f"expected a tick every 5 s from 15 to 50, got {n_ticks}"
    # No wait asked for longer than the tick interval except the last, plain one.
    assert all(w <= 5.0 + 1e-9 for w in wake.waits[:-1])
    assert wake.waits[-1] <= WATCH_STOP_BEFORE_CYCLE_S + 1e-9
    assert app.dashboard.watch is not None and app.dashboard.watch.ticks == n_ticks
    # Every tick was told the budget it had and the worst one request can take.
    assert WATCH_STOP_BEFORE_CYCLE_S == WATCH_REQUEST_WORST_S + 0.5 == 5.5
    assert all(k["request_worst_s"] == WATCH_REQUEST_WORST_S for k in builder.kwargs)
    assert [round(k["budget_s"]) for k in builder.kwargs][:3] == [45, 40, 35]


def test_a_stop_asked_in_the_gap_woke_the_watch_at_once():
    """The wait this replaces ended at once on a stop; so does the sub-loop, without one more
    tick and without waiting out the remainder."""
    clock = Clock()
    builder = Builder(clock)
    wake = Wake(clock, set_on_wait=2)               # the stop arrives in the second wait
    app = _app(clock, builder, wake=wake)
    wake.on_wake = lambda: setattr(app, "_stop", True)    # `request_stop` sets both
    app._watch_until(60.0)
    assert len(wake.waits) == 2, f"the sub-loop kept waiting after a stop: {wake.waits}"
    assert clock.t == pytest.approx(10.0)
    assert len(builder.calls) == 1, "a tick was taken after the stop"


def test_with_the_watch_off_the_gap_was_the_plain_wait():
    """Equivalence: no ``held_watch`` (mode off, no reader, a reporting build) is exactly the wait
    the loop always had: one ``wait`` of the cycle's remainder, no request, no publish."""
    clock = Clock()
    wake = Wake(clock)
    app = _app(clock, None, wake=wake, with_watch=False)
    n = {"c": 0}

    def run_once(now=None):
        n["c"] += 1
        if n["c"] == 2:
            app.request_stop()
        return _cycle()

    app.run_once = run_once                         # type: ignore[method-assign]
    t0 = time.monotonic()
    app.run(max_cycles=None)
    assert len(wake.waits) == 1, wake.waits          # one gap, one plain wait
    assert 59.0 < wake.waits[0] <= 60.0
    assert app.dashboard.watch is None
    assert time.monotonic() - t0 < 5.0


def test_a_finite_run_never_watched():
    """``--once`` and ``--cycles N`` asked for a count and read what came back: the sub-loop
    that reads the venue between cycles is for the service, which passes no count."""
    clock = Clock()
    builder = Builder(clock)
    app = _app(clock, builder)
    assert app._watch_wanted(max_cycles=None) is True
    assert app._watch_wanted(max_cycles=1) is False
    assert app._watch_wanted(max_cycles=0) is False
    app.held_watch.mode = "off"
    assert app._watch_wanted(max_cycles=None) is False


# ================================================= stops at once, and says why
def test_the_watch_kept_polling_a_flat_book():
    clock = Clock()
    builder = Builder(clock)
    wake = Wake(clock)
    app = _app(clock, builder, held=(), wake=wake)
    app._watch_until(60.0)
    assert builder.calls == []
    assert wake.waits == [60.0], "a flat book is the plain wait, in one piece"
    reading = app.dashboard.watch
    assert reading is not None and reading.state == "idle" and "no open long" in reading.reason


def test_the_watch_asked_a_venue_that_had_a_breaker_open():
    clock = Clock()
    builder = Builder(clock, hold="api.webull.com: breaker open (640s)")
    wake = Wake(clock)
    app = _app(clock, builder, wake=wake)
    app._watch_until(60.0)
    assert builder.calls == []
    assert wake.waits == [60.0]
    reading = app.dashboard.watch
    assert reading.state == "stopped" and "breaker open (640s)" in reading.reason


def test_the_watch_stopped_mid_gap_when_a_breaker_opened():
    """Open between two ticks: the very next gate stops it, and the rest is the plain wait."""
    clock = Clock()
    builder = Builder(clock)
    wake = Wake(clock)
    app = _app(clock, builder, wake=wake)

    real_refresh = builder.refresh

    def refresh(*a, **kw):
        out = real_refresh(*a, **kw)
        if len(builder.calls) == 3:
            builder.hold = "api.webull.com: rate limited (HTTP 429); breaker open (900s)"
        return out

    builder.refresh = refresh                       # type: ignore[method-assign]
    app._watch_until(60.0)
    assert len(builder.calls) == 3
    assert clock.t == pytest.approx(60.0)
    assert app.dashboard.watch.state == "stopped"


def test_the_watch_read_through_a_host_sleep():
    """The host slept between two ticks: the monotonic clock did not see it, the wall clock did.
    A tick on a clock and a book it has just learned are stale would publish a number from before
    the sleep as though it were from now; the watch stops and the cycle reconciles."""
    clock = Clock()
    builder = Builder(clock)
    wake = Wake(clock, sleep_on_wait=(3, 600.0))
    app = _app(clock, builder, wake=wake)
    app._watch_until(60.0)
    assert len(builder.calls) == 2, "a tick was taken on the far side of the sleep"
    assert app.dashboard.watch.state == "stopped"
    assert "slept" in app.dashboard.watch.reason


def test_a_position_at_another_venue_or_a_short_was_read():
    """The watch reads the lots this broker is the venue for, and only longs. A lot stamped at
    another venue is one this broker cannot sell, and a short is a ledger inconsistency."""
    clock = Clock()
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.0, fees=0.1, filled_at=WALL0,
                       spread_at_fill=0.1, venue="webull"))
    pf.apply_fill(Fill(occ_symbol=OCC2, quantity=1, price=1.0, fees=0.1, filled_at=WALL0,
                       spread_at_fill=0.1, venue="robinhood"))
    app = _app(clock, Builder(clock))
    app.engine.portfolio = pf
    assert app._watch_symbols() == [OCC]


# ============================================================ what it publishes
def test_the_watch_acted_on_a_missing_or_one_sided_quote(tmp_path: Path):
    """The mistake the design note names: ``UNPRICEABLE`` closes a lot, and a fast watch draws
    twelve times the chances to read a one-sided blink. This group only publishes, but a
    one-sided, crossed, NaN or missing quote must never be published as a mark -- and the engine
    and the broker must not be touched (they are strict: any attribute raises)."""
    clock = Clock()
    held = (OCC, OCC2, "TSLA261016C00370000", "TSLA261016C00380000", "TSLA261016C00390000")
    stamp = WALL0 - dt.timedelta(seconds=2)
    answers = {
        held[0]: Answer(_quote(held[0], 1.00, 1.10), stamp),            # good
        held[1]: Answer(_quote(held[1], 0.0, 0.50), stamp),             # one-sided
        held[2]: Answer(_quote(held[2], 2.00, 1.00), stamp),            # crossed
        held[3]: Answer(_quote(held[3], float("nan"), 1.0), stamp),     # NaN
        # held[4]: not answered at all
    }
    builder = Builder(clock, answers=answers)
    rec = HeldWatchRecorder(tmp_path)
    app = _app(clock, builder, held=held, recorder=rec)
    assert app._watch_tick() is True

    reading = app.dashboard.watch
    assert dict(reading.marks) == {held[0]: pytest.approx(1.05)}
    assert set(reading.quotes) == {held[0]}
    ticks = rec.ticks(dt.date(2026, 10, 13))
    assert len(ticks) == 1
    by_occ = {c["occ"]: c for c in ticks[0]["contracts"]}
    assert by_occ[held[0]]["mark"] == pytest.approx(1.05)
    assert by_occ[held[1]]["bid"] == 0.0 and by_occ[held[1]]["mark"] is None
    assert by_occ[held[2]]["mark"] is None
    assert by_occ[held[3]]["bid"] is None and by_occ[held[3]]["mark"] is None   # NaN is unknown
    assert by_occ[held[4]]["bid"] is None and by_occ[held[4]]["mark"] is None   # asked, no answer


def test_a_skipped_tick_published_a_mark_it_did_not_read():
    """A tick the reservation refused reads nothing: it must not republish the last marks as if
    they were fresh. The reading says it skipped, and the last marks keep their true age."""
    clock = Clock()
    app = _app(clock, Builder(clock))
    assert app._watch_tick() is True
    first = app.dashboard.watch
    assert first.at == WALL0 and dict(first.marks)

    clock.t = 5.0
    app.held_watch.builder.skipped = "the shared option window has 6 of 48 left"
    assert app._watch_tick() is True
    second = app.dashboard.watch
    assert second.at == first.at, "a skipped tick restamped the last mark as new"
    assert second.skipped and "6 of 48" in second.skipped
    assert second.state == "on"


def test_a_tick_that_read_nothing_was_painted_healthy():
    """A request that failed, or one answered with no two-sided quote, is a tick that read no
    price. The reading says so and the health row calls it degraded; it is never green."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    clock = Clock()
    builder = Builder(clock, answers={})              # asked, and the venue returned nothing
    app = _app(clock, builder)
    assert app._watch_tick() is True
    reading = app.dashboard.watch
    assert dict(reading.marks) == {} and reading.skipped == "the request returned nothing"
    health = {h["source"]: h for h in
              TestClient(create_app(app.dashboard)).get("/api/health").json()}
    assert health["held_watch"]["status"] == "degraded"

    # One-sided everywhere: the venue answered, there is no price.
    builder.answers = {OCC: Answer(_quote(OCC, 0.0, 0.5), WALL0)}
    clock.t = 5.0
    assert app._watch_tick() is True
    assert "no two-sided quote" in app.dashboard.watch.skipped


def test_the_watch_published_into_the_cycle_s_own_state():
    """What the watch publishes goes to ``DashboardState.watch`` and nowhere else: not to the
    cycle's marks, snapshot, history or view (a three-row book there would blank every panel)."""
    clock = Clock()
    app = _app(clock, Builder(clock))
    state = app.dashboard
    before = (state.snapshot, state.marks, list(state.cycles), state.clusters, state._view)
    for _ in range(3):
        clock.t += 5.0
        assert app._watch_tick() is True
    after = (state.snapshot, state.marks, list(state.cycles), state.clusters, state._view)
    assert all(a is b or a == b for a, b in zip(before, after, strict=True))
    assert state.watch is not None and state.watch.ticks == 3


def test_the_watch_spot_was_read_and_published():
    """TSLA's print is read every tick and is published (the page's header and the later engine
    group read it); a missing one is ``None``, never a stale number."""
    clock = Clock()
    app = _app(clock, Builder(clock))
    assert app._watch_tick() is True
    assert app.dashboard.watch.spot == 351.25
    assert app.dashboard.watch.spot_at == WALL0 - dt.timedelta(seconds=2)


# ===================================== a tick never outlives the gap it was given (N1)
def _slow_world(tmp_path: Path, *, option_s: float, stock_s: float, answers: bool):
    """The REAL builder and sub-loop over a fake reader whose requests take ``option_s`` and
    ``stock_s`` of one shared timeline (the clock, the wake and the venue are one): the worst
    case of the verifier's N1 is 5 s each."""
    from tests.test_held_watch_data_plane import ROOMY, WatchReader, _book, _builder
    from tests.test_webull_chain_production_cap import Timeline

    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[100:102]
    tl = Timeline()
    started: list[tuple[str, float]] = []

    class Slow(WatchReader):
        def watch_snapshot(self, symbols):
            started.append(("option", tl.t))
            tl.t += option_s
            return self._answers(symbols) if answers else {}

        def watch_stock_snapshot(self, symbol):
            started.append(("stock", tl.t))
            tl.t += stock_s
            return self._print()

    reader = Slow(tl, quotes, rows)
    builder = _builder(tmp_path, reader, tl, held)
    assert builder.fetch(tl.wall()) is not None
    app = _app(Clock(), builder, held=held)
    app.held_watch.host_clock = lambda: (tl.wall(), tl.t)
    app._wake = Wake(tl)                              # type: ignore[arg-type]
    return app, tl, started


def test_a_tick_extended_the_gap_it_was_given(tmp_path: Path):
    """The verifier's N1, reproduced: gap start 50.75 s, a venue that takes its five-second
    timeout on both endpoints. The old four-second margin started a tick with 4.25 s left and
    the next cycle began 5.75 s late. Swept across start offsets: the gap ends at its deadline
    and no request is STARTED with less than its worst case left."""
    for start in (20.0, 30.0, 41.5, 44.0, 47.25, 50.0, 50.75, 51.5, 53.0, 54.4, 55.75, 58.0):
        app, tl, started = _slow_world(tmp_path / f"s{start}", option_s=5.0, stock_s=5.0,
                                       answers=True)
        tl.t = start
        app._watch_until(60.0)
        assert tl.t == pytest.approx(60.0), (
            f"start {start}: the next cycle begins at {tl.t:.2f} against a deadline of 60")
        late = [(k, t) for k, t in started if t + WATCH_REQUEST_WORST_S > 60.0 + 1e-9]
        assert not late, f"start {start}: requests begun too late to finish: {late}"


def test_a_failed_option_request_was_followed_by_a_stock_request(tmp_path: Path):
    """Every option request times out (five seconds, nothing back): the stock print is not asked
    on that tick, so a tick costs one timeout and not two, and the gap still ends on time."""
    app, tl, started = _slow_world(tmp_path, option_s=5.0, stock_s=5.0, answers=False)
    tl.t = 10.0
    app._watch_until(60.0)
    assert tl.t == pytest.approx(60.0)
    kinds = [k for k, _ in started]
    assert kinds and set(kinds) == {"option"}, f"a stock print was asked after a timeout: {kinds}"
    assert "returned nothing" in (app.dashboard.watch.skipped or "")


# =============================== the exchange session, not the book alone (N3)
def _at(y: int, m: int, d: int, hh: int, mm: int = 0, ss: int = 0) -> dt.datetime:
    """An Eastern wall-clock reading, as the host clock would give it (aware UTC)."""
    return dt.datetime(y, m, d, hh, mm, ss, tzinfo=ET).astimezone(dt.UTC)


@pytest.mark.parametrize("label,wall,words", [
    ("a Friday evening", _at(2026, 10, 16, 20, 0), "after the close"),
    ("a Saturday", _at(2026, 10, 17, 11, 0), "weekend"),
    ("July 3 2026, a full closure", _at(2026, 7, 3, 11, 0), "holiday"),
    ("Thanksgiving", _at(2026, 11, 26, 11, 0), "holiday"),
    ("before the open", _at(2026, 10, 13, 9, 15), "before the open"),
    ("the day after Thanksgiving, past its 13:00 close", _at(2026, 11, 27, 14, 0),
     "after the close"),
])
def test_a_lot_held_past_the_bell_was_polled_all_night(label, wall, words):
    """The verifier's N3: the gate was the book alone, so a lot still held after the bell was read
    every five seconds all night and all weekend (about 14 MB a night, 52 MB a weekend, for a
    market that is not moving). Gated on the exchange calendar: never a hard-coded time, never
    UTC, and an early close is the calendar's own 13:00. The page is told, not left silent."""
    clock = Clock(base=wall)
    builder = Builder(clock)
    wake = Wake(clock)
    app = _app(clock, builder, wake=wake)
    app._watch_until(60.0)
    assert builder.calls == [], f"{label}: the closed exchange was read"
    assert wake.waits == [60.0], "the gap is the plain wait, in one piece"
    reading = app.dashboard.watch
    assert reading is not None and reading.state == "idle", reading
    assert "exchange is closed" in reading.reason and words in reading.reason, reading.reason
    # And the dashboard says so where the operator reads sources.
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    row = {h["source"]: h for h in
           TestClient(create_app(app.dashboard)).get("/api/health").json()}["held_watch"]
    assert row["status"] == "unknown" and "exchange is closed" in row["detail"]


def test_the_watch_read_the_exchange_inside_the_session_and_the_early_close():
    """The gate is not a blanket refusal: inside the session, and inside an early-close day's
    shortened one, it ticks."""
    for wall in (_at(2026, 10, 13, 10, 0), _at(2026, 10, 16, 15, 58), _at(2026, 11, 27, 12, 30)):
        clock = Clock(base=wall)
        builder = Builder(clock)
        app = _app(clock, builder)
        app._watch_until(60.0)
        assert len(builder.calls) >= 5, wall


def test_the_watch_kept_reading_through_the_closing_bell(tmp_path: Path):
    """The bell rings mid-gap (15:59:10 ET, a 60 s gap): the ticks before 16:00:00 are read, the
    ones after are not, and the reading says the exchange is closed."""
    clock = Clock(base=_at(2026, 10, 13, 15, 59, 10))
    builder = Builder(clock)
    app = _app(clock, builder)
    app._watch_until(60.0)
    walls = [w for _s, w, _p in builder.calls]
    assert walls and all(w < _at(2026, 10, 13, 16, 0) for w in walls), walls
    assert len(walls) == 9, f"ticks at 5 s from 15:59:15 to 15:59:55, got {len(walls)}"
    assert app.dashboard.watch.state == "idle"
    assert "after the close" in app.dashboard.watch.reason


# ===================== a quote's own stamp, end to end through the loop and the page (B2)
def test_a_quote_stamped_three_hours_ago_was_drawn_live_zero_seconds(tmp_path: Path):
    """The verifier's B2, through the real tick and the real endpoint: a two-sided quote the venue
    last changed THREE HOURS ago is not a mark. The position keeps the cycle's, labelled the
    cycle's with its own age; nothing is drawn "live 0 s"."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    now = dt.datetime.now(dt.UTC)
    clock = Clock(base=now)
    old = {OCC: Answer(_quote(OCC, 1.00, 1.10), now - dt.timedelta(hours=3))}
    builder = Builder(clock, answers=old)
    rec = HeldWatchRecorder(tmp_path)
    app = _app(clock, builder, recorder=rec)
    state = app.dashboard
    cycle_at = now - dt.timedelta(seconds=21)
    # G13 (17 Nov 2026): a cycle mark is dated by its book, so the cycle states the age of the
    # book it read (none: read at the instant the cycle ran), as `get_marks` always does.
    from tbot.compute.freshmark import Mark
    state.marks_detail = {OCC: Mark(value=0.50, basis="recorded", effective_age_s=0.0,
                                    recorded=0.50)}
    state.marks_detail_at = cycle_at
    state.publish_cycle(CycleResult(at=cycle_at, level=Level.L4_FULL, market_open=True,
                                    news_items=0, clusters=0, candidates=0),
                        marks={OCC: 0.50}, snapshot=None, clusters=[])
    assert app._watch_tick() is True

    reading = state.watch
    assert dict(reading.marks) == {}, "a three-hour-old quote was published as a mark"
    assert "10800s old" in (reading.skipped or "") and "30s" in reading.skipped
    row = TestClient(create_app(state)).get("/api/positions").json()[0]
    assert row["mark"] == pytest.approx(0.50), "the stale quote replaced the cycle's mark"
    assert row["mark_source"] == "cycle" and 15.0 <= row["mark_age_s"] <= 40.0
    (tick,) = rec.ticks(now.astimezone(ET).date())
    c = tick["contracts"][0]
    assert c["mark"] is None and c["quote_age_s"] == 10800.0 and "10800s old" in c["mark_gap"]
    assert c["stamp"] == "stamped"


def test_a_fresh_quote_was_drawn_with_the_age_of_its_receipt_alone(tmp_path: Path):
    """The other half: a quote stamped 4 s before it was received is a mark, dated by the venue's
    stamp (so its age is the receipt age plus 4 s), with the stamp state beside it; a quote with
    no stamp is published with the receipt age and says it is not stamped; one stamped in the
    future says so and is not called "did not stamp"."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    now = dt.datetime.now(dt.UTC)
    occ3 = "TSLA261016C00370000"
    answers = {
        OCC: Answer(_quote(OCC, 1.00, 1.10), now - dt.timedelta(seconds=4)),
        OCC2: Answer(_quote(OCC2, 2.00, 2.10), None),
        occ3: Answer(_quote(occ3, 3.00, 3.10), now + dt.timedelta(minutes=10)),
    }
    clock = Clock(base=now)
    app = _app(clock, Builder(clock, answers=answers), held=(OCC, OCC2, occ3))
    app.dashboard.publish_cycle(
        CycleResult(at=now - dt.timedelta(seconds=30), level=Level.L4_FULL, market_open=True,
                    news_items=0, clusters=0, candidates=0),
        marks={OCC: 0.5, OCC2: 0.5, occ3: 0.5}, snapshot=None, clusters=[])
    assert app._watch_tick() is True
    rows = {r["symbol"]: r for r in
            TestClient(create_app(app.dashboard)).get("/api/positions").json()}
    fresh, unstamped, future = rows[OCC], rows[OCC2], rows[occ3]
    assert fresh["mark_source"] == "watch" and fresh["quote_stamp"] == "stamped"
    assert 4.0 <= fresh["quote_age_s"] <= 8.0 and fresh["mark_age_s"] >= fresh["quote_age_s"]
    assert fresh["mark_stale"] is False
    assert unstamped["mark_source"] == "watch" and unstamped["quote_stamp"] == "unstamped"
    assert unstamped["quote_age_s"] is None and unstamped["mark_age_s"] < 5.0
    assert "did not stamp" in unstamped["mark_basis"]
    assert future["quote_stamp"] == "future" and future["quote_age_s"] is None
    assert "FUTURE" in future["mark_basis"] and "did not stamp" not in future["mark_basis"]


# ================================================== the real builder, end to end
def test_the_watch_published_the_marks_it_read_between_two_cycles(tmp_path: Path):
    """The whole path with the REAL builder and a fake venue: scan, then a gap of ticks that read
    the held contracts, publish the marks to the dashboard and record each tick to disk."""
    from tests.test_held_watch_data_plane import ROOMY, WatchReader, _book, _builder
    from tests.test_webull_chain_production_cap import Timeline

    rows, quotes = _book(**ROOMY)
    held = sorted(quotes)[100:102]
    tl = Timeline()
    reader = WatchReader(tl, quotes, rows)
    builder = _builder(tmp_path, reader, tl, held, suspend_warm_while_held=True)
    assert builder.fetch(tl.wall()) is not None

    clock = Clock()
    clock.t = 2.0
    rec = HeldWatchRecorder(tmp_path)
    app = _app(clock, builder, held=held, recorder=rec)
    app.held_watch.host_clock = lambda: (tl.wall(), clock.t)   # one timeline for the venue
    wake = Wake(clock)
    orig_wait = wake.wait

    def wait(timeout=None):
        out = orig_wait(timeout)
        tl.t = clock.t
        return out

    wake.wait = wait                                # type: ignore[method-assign]
    app._wake = wake
    app._watch_until(60.0)

    reading = app.dashboard.watch
    assert reading is not None and reading.state == "on" and reading.ticks >= 8
    assert set(reading.marks) == set(held)
    for sym in held:
        assert reading.marks[sym] == pytest.approx(
            (quotes[sym].bid + quotes[sym].ask) / 2.0)
    assert reading.spot == 350.0
    assert reading.window_cap == SNAPSHOT_REQUESTS_PER_60S and reading.window_used >= 1
    assert len(reader.watch_at) == reading.ticks
    day_rows = rec.ticks(tl.wall().astimezone(ET).date())
    assert len(day_rows) == reading.ticks
    assert day_rows[0]["requests"] == {"option": 1, "stock": 1}
    assert day_rows[0]["window"]["k_last"] == builder._scan_reserve()
    assert app.engine.broker.venue == "webull"      # and nothing else was touched (strict fakes)


def test_a_restart_relied_on_something_the_watch_held_in_memory(tmp_path: Path):
    """Nothing in memory is relied on: a fresh ``HeldWatch`` and a fresh recorder over the same
    directory behave the same, and a tick already on disk is not written twice."""
    clock = Clock()
    rec_a = HeldWatchRecorder(tmp_path)
    app_a = _app(clock, Builder(clock), recorder=rec_a)
    assert app_a._watch_tick() is True
    rec_b = HeldWatchRecorder(tmp_path)             # the process after a restart
    app_b = _app(clock, Builder(clock), recorder=rec_b)
    assert app_b._watch_tick() is True              # same instant: same natural key
    assert len(rec_b.ticks(dt.date(2026, 10, 13))) == 1
    clock.t = 5.0
    assert app_b._watch_tick() is True
    assert len(rec_b.ticks(dt.date(2026, 10, 13))) == 2
    assert app_b.dashboard.watch.ticks == 2         # this process's own count: no memory of A
