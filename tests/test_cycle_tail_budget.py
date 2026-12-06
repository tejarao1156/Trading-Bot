"""N3a (19 Nov 2026): the record-only steps after the tick cannot delay the next cycle.

On 18 Nov the steps after ``engine.tick`` ran for 44 to 70 seconds in four of the day's five late
cycles, and nothing bounded them: the next cycle starts when ``run_once`` has ended, so every second
of the tail was a second late. The budget is one number, the room left in the cycle after the tick
(``cycle_seconds`` less the time used, less a reserve), and the steps after the tick come in three
classes (``docs/audit/research/loop-after-tick-budget-2026-11-19.md`` section 7.2):

* A, always run: the manual-close resolution, the post-exit trace, the history write, the
  recorders, learning and the dashboard publish. Trading, an exit or the page depend on them.
* B, resumable: skipped when there is no room and resumed by their own cursor, gate or count.
* O, optional: skipped for one cycle and the sample is lost (and said).

Nothing here sleeps: the clock is a fake that each stage spy moves. Every test is named after the way
the budget goes wrong.
"""
from __future__ import annotations

import datetime as dt
import logging
import types

import pytest

import tbot.app as app_module
from tbot.app import (
    TAIL_LOCAL_MIN_ROOM_S,
    TAIL_MAX_CONSECUTIVE_SKIPS,
    TAIL_NETWORK_MIN_ROOM_S,
    TAIL_RESERVE_S,
    Application,
)
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState

AT = dt.datetime(2026, 11, 20, 15, 0, 0, tzinfo=dt.UTC)

#: Every step after the tick that is not class A, in the order ``run_once`` calls them.
SKIPPABLE = ("_run_macd_rsi_watcher", "_run_lab", "_run_parameter_candidates", "_run_vrp_shadow",
             "_run_parameter_tuner_nightly", "_run_shadow_auto_promotion",
             "_run_drive_earn_back_nightly", "_resolve_shadow_due", "_mirror_ledger")
#: The class A steps: a trade, an exit's record or the page depends on each.
ALWAYS = ("_resolve_manual_close_requests", "_record_post_exit_trace", "_record_history",
          "_record_premarket", "_record_macd_rsi", "_record_observability", "_record_refusals",
          "_record_long_term_giveback_shadow", "_record_long_term_trend_shadow", "_learn")


class FakeClock:
    """The tail's own clock. ``advance`` is the only thing that moves it."""

    def __init__(self) -> None:
        self.t = 5000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class FakeEngine:
    """Just what ``run_once`` reads from the engine. ``tick`` costs ``tick_s`` of the fake clock."""

    def __init__(self, clock: FakeClock, tick_s: float) -> None:
        self.clock = clock
        self.tick_s = tick_s
        self.portfolio = Portfolio(starting_cash=5000.0)
        self.last_snapshot = None
        self.last_clusters: list = []
        self.last_exit_look: dict = {}
        self.manual_close_requested = frozenset()
        self.cycles = 0

    def begin_cycle(self, at):
        return None

    def tick(self, at):
        self.clock.advance(self.tick_s)
        self.cycles += 1
        return CycleResult(at=at, level=Level.L4_FULL, market_open=True, news_items=0,
                           clusters=0, candidates=0)

    def marks(self):
        return {}

    def protection_readings(self):
        return {}


class Rig:
    """An ``Application`` whose every stage after the tick is a spy that records its call."""

    def __init__(self, monkeypatch, *, tick_s: float, costs: dict[str, float] | None = None,
                 cycle_s: float = 60.0, dashboard: bool = False, mirror: bool = True) -> None:
        self.clock = FakeClock()
        self.calls: list[str] = []
        self.costs = dict(costs or {})
        monkeypatch.setattr(app_module, "_tail_clock", self.clock)
        monkeypatch.setattr(app_module, "_tail_wall", lambda: 1_790_000_000.0 + self.clock.t)
        monkeypatch.setattr(app_module, "refresh_rates", lambda **k: None)
        self.engine = FakeEngine(self.clock, tick_s)
        state = (DashboardState(config={"symbol": "TSLA", "capital": 5000.0,
                                        "cycle_seconds": cycle_s},
                                portfolio=self.engine.portfolio) if dashboard else None)
        self.app = Application(config={"cycle_seconds": cycle_s}, engine=self.engine,
                               fetcher=None, registry=None, dashboard=state)
        self.app.macd_rsi_watcher = object()          # a watcher exists; its call is the spy
        if mirror:
            self.app.mirror = types.SimpleNamespace(stage_budget_s=21.0)
            self.app.conn = object()
        for name in (*SKIPPABLE, *ALWAYS, "_apply_capital_events", "_apply_manual_close_requests",
                     "_observe_cadence", "_settle_postmortems", "_publish_live_tiers"):
            self._spy(name)
        self.app._venue_status = lambda at: None

    def _spy(self, name: str) -> None:
        def stage(*a, **k):
            self.calls.append(name)
            self.clock.advance(self.costs.get(name, 0.0))

        setattr(self.app, name, stage)

    def cycle(self) -> CycleResult:
        return self.app.run_once(AT)


@pytest.fixture()
def handler():
    """The application's own logger, because a caplog handler can be dropped by ``build``."""
    seen: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record)

    keep = _Keep(level=logging.DEBUG)
    app_module.log.addHandler(keep)
    old = app_module.log.level
    app_module.log.setLevel(logging.DEBUG)
    yield seen
    app_module.log.removeHandler(keep)
    app_module.log.setLevel(old)


# ============================================================= the budget itself
def test_record_only_steps_pushed_the_next_cycle_late(monkeypatch):
    """The mistake: nothing bounded the steps after the tick, so a tick that ended at 55 of 60
    seconds was followed by the watcher, the mirror, the lab, the candidates, the VRP marks, three
    nightly gates and the shadow resolution, every one of them at full length. With the tick at 55
    seconds none of the skippable steps is called; with a 15 second tick all of them are."""
    late = Rig(monkeypatch, tick_s=55.0)
    late.cycle()
    ran = [n for n in late.calls if n in SKIPPABLE]
    assert ran == [], f"steps that wait for nothing ran with 2 seconds of room: {ran}"
    assert [n for n in ALWAYS if n not in late.calls] == [], "an A step was skipped"

    normal = Rig(monkeypatch, tick_s=15.0)
    normal.cycle()
    missing = [n for n in SKIPPABLE if n not in normal.calls]
    assert missing == [], f"a normal cycle skipped steps it had room for: {missing}"


def test_the_budget_skipped_a_step_that_had_room(monkeypatch):
    """The threshold is the room, not a flag: a network step needs ``TAIL_NETWORK_MIN_ROOM_S`` and a
    local one ``TAIL_LOCAL_MIN_ROOM_S``. Room is the cycle's seconds less the time used less the
    reserve, so a tick that leaves exactly enough runs the step and one second more does not."""
    cycle_s = 60.0
    # room after the tick = 60 - tick - reserve
    local_edge = cycle_s - TAIL_RESERVE_S - TAIL_LOCAL_MIN_ROOM_S
    network_edge = cycle_s - TAIL_RESERVE_S - TAIL_NETWORK_MIN_ROOM_S
    assert local_edge > network_edge
    rig = Rig(monkeypatch, tick_s=local_edge - 0.5)
    rig.cycle()
    assert "_run_lab" in rig.calls, "a local step with room was skipped"
    assert "_run_macd_rsi_watcher" not in rig.calls, "a network step ran with too little room"
    assert "_mirror_ledger" not in rig.calls

    rig2 = Rig(monkeypatch, tick_s=local_edge + 0.5)
    rig2.cycle()
    assert "_run_lab" not in rig2.calls, "a local step ran with too little room"

    rig3 = Rig(monkeypatch, tick_s=network_edge - 0.5)
    rig3.cycle()
    assert "_run_macd_rsi_watcher" in rig3.calls and "_mirror_ledger" in rig3.calls


def test_a_trade_dependent_step_was_skipped_for_lack_of_time(monkeypatch):
    """The mistake this guards: putting an A step behind the guard. At 100 seconds into a 60 second
    cycle the manual-close resolution, the post-exit trace, learning with this cycle's fills and the
    dashboard publish still run. The resolution is the one that would leave a request ``pending``
    for ever (and sell a later re-buy of the same contract); the publish is the only setter of the
    marks the next proposers read."""
    rig = Rig(monkeypatch, tick_s=100.0, dashboard=True)
    rig.engine.marks = lambda: {"TSLA261120C00400000": 3.21}
    rig.cycle()
    for name in ("_resolve_manual_close_requests", "_record_post_exit_trace", "_learn"):
        assert name in rig.calls, f"{name} was skipped for lack of time"
    assert rig.app.dashboard.marks == {"TSLA261120C00400000": 3.21}, (
        "the cycle's marks were not published: the next proposers would price off the old ones")


def test_a_resumable_step_was_starved_for_ever(monkeypatch):
    """A skipped watcher and a skipped mirror resume on their own, so skipping is harmless once; a
    host whose every tick is late would skip them for ever, and the mirror would fall behind. After
    ``TAIL_MAX_CONSECUTIVE_SKIPS`` skips in a row the step is forced to run (under its own bound),
    and the count starts again."""
    rig = Rig(monkeypatch, tick_s=58.0)
    ran_on: list[int] = []
    for n in range(1, TAIL_MAX_CONSECUTIVE_SKIPS + 3):
        rig.calls.clear()
        rig.cycle()
        if "_run_macd_rsi_watcher" in rig.calls and "_mirror_ledger" in rig.calls:
            ran_on.append(n)
        # an optional step has no cap: it is counted and said, never forced
        assert "_run_lab" not in rig.calls, f"cycle {n}: an optional step was forced"
    assert ran_on == [TAIL_MAX_CONSECUTIVE_SKIPS + 1], (
        f"the watcher and the mirror ran on cycles {ran_on}, expected one forced run after "
        f"{TAIL_MAX_CONSECUTIVE_SKIPS} skips")


def test_a_skipped_mirror_lost_rows(monkeypatch, tmp_path):
    """Rows written in a cycle whose mirror was skipped reach Postgres in the next cycle: the mirror
    resumes from its cursor on disk, and skipping must not move the cursor. Uses the real mirror
    against the fake Postgres the mirror's own tests use."""
    from tbot.storage.db import connect, migrate
    from tbot.storage.postgres import PostgresMirror
    from tests.test_postgres_mirror_covers_the_trade_record import (
        UNREACHABLE,
        FakePg,
        _a_days_trading,
        _everything,
    )

    ledger = connect(tmp_path / "t.sqlite3")
    migrate(ledger)
    try:
        _a_days_trading(ledger)
        pg = FakePg(_everything())
        mirror = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
        mirror._conn = pg

        tight = Rig(monkeypatch, tick_s=58.0)
        tight.app.mirror, tight.app.conn = mirror, ledger
        del tight.app._mirror_ledger                      # the real method, not the spy
        tight.cycle()
        assert not pg.inserted, "the mirror ran with no room, so this test proves nothing"

        roomy = Rig(monkeypatch, tick_s=10.0)
        roomy.app.mirror, roomy.app.conn = mirror, ledger
        del roomy.app._mirror_ledger
        roomy.cycle()
        for table in ("fill", "order_events", "decision", "rejection"):
            assert pg.inserted.get(table), f"{table}: rows written before the skip never arrived"
    finally:
        ledger.close()


def test_the_mirror_got_more_time_than_the_cycle_had_left(monkeypatch):
    """The mirror's stage has its own budget (21 s). Called with ``room_s`` the budget is clamped to
    what the cycle has left, never below the forced minimum, and put back after the call, also when
    the mirror raises."""
    mirror = types.SimpleNamespace(stage_budget_s=21.0, seen=[], boom=False)

    def mirror_local(conn):
        mirror.seen.append(mirror.stage_budget_s)
        if mirror.boom:
            raise RuntimeError("the pooler fell over")
        return 0

    mirror.mirror_local = mirror_local
    mirror.pending = lambda: False
    app = Application(config={"cycle_seconds": 60.0}, engine=FakeEngine(FakeClock(), 0.0),
                      fetcher=None, registry=None, dashboard=None)
    app.mirror, app.conn = mirror, object()

    app._mirror_ledger(room_s=8.0)
    assert mirror.seen == [6.0], f"the stage was given {mirror.seen}, the cycle had 8 s left"
    assert mirror.stage_budget_s == 21.0, "the budget was left clamped for the next cycle"

    app._mirror_ledger(room_s=1.0)
    assert mirror.seen[-1] == app_module.MIN_FORCED_STAGE_S, "no floor under the clamped budget"

    app._mirror_ledger(room_s=500.0)
    assert mirror.seen[-1] == 21.0, "a roomy cycle was given less than the stage's own budget"

    mirror.boom = True
    app._mirror_ledger(room_s=8.0)                         # a failing mirror never raises
    assert mirror.stage_budget_s == 21.0, "a failing mirror left its budget clamped"

    app._mirror_ledger()                                   # no room given: as it always was
    assert mirror.seen[-1] == 21.0


def test_the_budget_helper_raised_inside_the_cycle(monkeypatch):
    """A cycle never raises. A clock that raises, a config that is not a mapping, and an
    ``Application`` built with ``__new__`` (many tests) all leave ``run_once`` returning a result
    with every step run: a budget that cannot be read is a budget that is off."""
    rig = Rig(monkeypatch, tick_s=55.0)

    def broken():
        raise RuntimeError("the clock fell over")

    monkeypatch.setattr(app_module, "_tail_clock", broken)
    result = rig.cycle()
    assert result is not None
    assert all(n in rig.calls for n in SKIPPABLE), "a broken budget skipped steps"

    bare = Application.__new__(Application)
    assert bare._tail_room_s(0.0) == float("inf")
    assert bare._tail_may_run("lab", 0.0, need=4.0) is True
    bare.config = "not a mapping"
    assert bare._tail_room_s(0.0) == float("inf")

    off = Rig(monkeypatch, tick_s=500.0, cycle_s=0.0)
    off.cycle()
    assert all(n in off.calls for n in SKIPPABLE), "cycle_seconds 0 means the budget is off"


def test_the_budget_was_on_for_a_cadence_shorter_than_its_own_reserve(monkeypatch):
    """A cadence under the reserve plus the network room (13 s) has no tail to budget: every
    optional step would be skipped for ever. The budget is off below ``TAIL_MIN_CYCLE_S``."""
    short = Rig(monkeypatch, tick_s=0.0, cycle_s=app_module.TAIL_MIN_CYCLE_S - 1.0)
    assert short.app._tail_room_s(short.clock.t - 100.0) == float("inf")
    assert app_module.TAIL_MIN_CYCLE_S >= TAIL_RESERVE_S + TAIL_NETWORK_MIN_ROOM_S


def test_a_skip_streak_leaked_across_a_roomy_cycle(monkeypatch):
    """The streak counts skips IN A ROW: a cycle that had room runs the step and starts the count
    again, so a step skipped four times, run once, is not forced on the next skip."""
    rig = Rig(monkeypatch, tick_s=58.0)
    for _ in range(TAIL_MAX_CONSECUTIVE_SKIPS - 1):
        rig.cycle()
    rig.engine.tick_s = 10.0
    rig.calls.clear()
    rig.cycle()
    assert "_run_macd_rsi_watcher" in rig.calls
    rig.engine.tick_s = 58.0
    for n in range(TAIL_MAX_CONSECUTIVE_SKIPS):
        rig.calls.clear()
        rig.cycle()
        assert "_run_macd_rsi_watcher" not in rig.calls, (
            f"cycle {n + 1} after a roomy one: the streak was not reset")
    rig.calls.clear()
    rig.cycle()
    assert "_run_macd_rsi_watcher" in rig.calls


def test_the_budget_skipped_a_step_that_does_not_exist(monkeypatch, handler):
    """A host with no watcher and no mirror has nothing to skip: the late cycle must not list them
    as skipped, and the streak must not count them."""
    rig = Rig(monkeypatch, tick_s=58.0, mirror=False)
    rig.app.macd_rsi_watcher = None
    rig.cycle()
    line = next(r.getMessage() for r in handler if r.getMessage().startswith("cycle_late:"))
    skipped = line.split("Skipped for lack of time:")[1].split("Wall clock")[0]
    assert "lab (1 in a row)" in skipped, line                 # the sentence is there, and
    assert "watcher" not in skipped and "mirror" not in skipped, line   # these are not in it
    assert "shadow_resolve" not in skipped, line
    assert rig.app._tail_streaks.get("watcher") is None and rig.app._tail_streaks.get("mirror") is None


def test_the_postmortem_check_was_lost_to_the_budget(monkeypatch):
    """The post-mortem has its own, older check (it skips when the cycle has already used its
    seconds; ``tests/test_the_postmortem_was_computed_and_nobody_ran_it.py`` pins its text). The new
    budget must still call it, with the cycle's stopwatch, and not guard it a second time."""
    rig = Rig(monkeypatch, tick_s=58.0)
    seen = []

    def post(at, *, cycle_started=None):
        seen.append(cycle_started)

    rig.app._settle_postmortems = post
    rig.cycle()
    assert len(seen) == 1 and seen[0] is not None, "the post-mortem lost its own stopwatch"


def test_the_stages_after_the_budget_kept_their_order():
    """The first-call order of the stages is read by existing tests and is the reason a stage may
    use another's output: the history write before the pre-market recorder, the lab before the
    publish (``publish_cycle`` reads the lab's cycle count), the publish before the mirror (the
    mirror is last, so a slow or skipped mirror never sits in front of an A step)."""
    import ast
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(Application.run_once)))
    first: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            first.setdefault(node.func.attr, node.lineno)
    order = ["tick", "_resolve_manual_close_requests", "_record_post_exit_trace",
             "_record_history", "_record_premarket", "_record_macd_rsi", "_run_macd_rsi_watcher",
             "_settle_postmortems", "_record_observability", "_record_refusals", "_run_lab",
             "_run_parameter_candidates", "_record_long_term_giveback_shadow",
             "_record_long_term_trend_shadow", "_learn", "_run_parameter_tuner_nightly",
             "_run_vrp_shadow", "_run_shadow_auto_promotion", "_run_drive_earn_back_nightly",
             "publish_cycle", "_resolve_shadow_due", "_mirror_ledger"]
    missing = [n for n in order if n not in first]
    assert not missing, f"run_once no longer calls {missing}"
    lines = [first[n] for n in order]
    assert lines == sorted(lines), {n: first[n] for n in order}


def test_the_mirror_was_still_inside_the_history_write_with_no_room_check():
    """``_record_history`` keeps its old behaviour for every other caller (default: mirror and
    resolve), and ``run_once`` is the one caller that moves both to the end of the tail."""
    import inspect

    sig = inspect.signature(Application._record_history)
    assert sig.parameters["mirror"].default is True
    assert sig.parameters["resolve"].default is True
    src = inspect.getsource(Application.run_once)
    assert "mirror=False" in src and "resolve=False" in src


def test_the_mirror_ran_with_no_connection(monkeypatch):
    """L12 (review, 20 Nov 2026): ``_tail_may_run(present=False)`` returns True ("nothing to skip"), so the
    mirror step's BODY ran with a mirror and no ledger connection (the old code returned before
    mirroring: ``if self.conn is None: return``). ``mirror_local(None)`` raised inside ``_mirror_ledger``'s
    own try and was logged at DEBUG. The body now runs only when there is a mirror AND a connection."""
    seen: list[object] = []

    class Mirror:
        stage_budget_s = 21.0

        def mirror_local(self, conn):
            seen.append(conn)

        def pending(self):
            return False

    rig = Rig(monkeypatch, tick_s=10.0, mirror=False)
    del rig.app._mirror_ledger                          # the real method
    rig.app.mirror = Mirror()
    rig.app.conn = None
    rig.cycle()
    assert seen == [], "the mirror was handed no connection"
    rig.app.conn = object()
    rig.cycle()
    assert len(seen) == 1 and seen[0] is rig.app.conn
