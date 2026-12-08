"""What the loop publishes for the Tesla chart (Part S, 7 Dec 2026): the one-minute tape and the F2 gate's prepared inputs, in ``DashboardState`` and ``CycleView``.

Record only. The two steps never raise (a cycle never raises), read what the cycle already holds (no request), place no order and are listed as a paper change (``app.py``
is on the paper path). Each test is named after the mistake it prevents. Nothing reads the live folder.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib
import re

import tbot.app as app_module
from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.web.api import CycleView, DashboardState, _capture_view
from tests import _long_term_f2_gate_support as gsup
from tests._tsla_chart_support import DAY, at, runtime
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import StubBarStage

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "tbot" / "app.py"
FIN = at(DAY, "10:15") + dt.timedelta(seconds=20)


class App(app_module.Application):
    """A bare object: the two steps read only these names."""

    def __init__(self, stage=None, gate=None, dashboard=None):
        self.bar_stage = stage
        self.long_term_gate = gate
        self.dashboard = dashboard if dashboard is not None else DashboardState()


def _stage(at_=FIN, mode="on"):
    return StubBarStage(gsup.cycle_at(DAY, at_), mode=mode)


# ------------------------------------------------------------------------------------------------- the tape
def test_the_published_tape_was_not_the_tape_the_gate_read():
    """The chart's tape and the tape ``long_term``'s own direction read is made from, in one cycle: the same bars, from the same book at the same clock (``result.at``)."""
    stage = _stage()
    app = App(stage)
    app._publish_minute_tape(FIN)
    tape = app.dashboard.minute_tape
    direction = app_module._long_term_direction(config=load_config({}), bar_stage=stage, venue_status=None, at=FIN)
    assert tape is not None and tape.at == FIN and tape.mode == "on" and tape.reason is None
    assert list(tape.bars) == list(direction.tape.bars) and len(tape.bars) > 20
    assert all(clock == FIN for _iv, clock in stage.asked), "every read of the book is at the cycle clock, never the wall clock"


def test_the_tape_was_published_as_a_live_list():
    """The published bars are an immutable copy (a tuple): the bar book's next cycle cannot change the chart's tape."""
    stage = _stage()
    app = App(stage)
    app._publish_minute_tape(FIN)
    assert isinstance(app.dashboard.minute_tape.bars, tuple)
    stage.series.bars.append(stage.series.bars[-1])
    assert len(app.dashboard.minute_tape.bars) == len(stage.series.bars) - 1


def test_a_tape_publish_fault_stopped_the_cycle():
    """A book that raises, a stage with no ``reason``, no dashboard: the step never raises; the tape carries the reason."""
    class Boom(StubBarStage):
        def trading_series(self, interval, now=None):
            raise RuntimeError("the book exploded")

    app = App(Boom(None))
    app._publish_minute_tape(FIN)                                               # does not raise
    t = app.dashboard.minute_tape
    assert t is None or (not t.bars and t.reason)
    nodash = App(_stage())
    nodash.dashboard = None
    nodash._publish_minute_tape(FIN)                                            # no dashboard: silent
    bare = App(_stage())
    del bare.dashboard
    bare._publish_minute_tape(FIN)


def test_no_series_was_published_as_a_tape_with_no_reason():
    """The book gave no usable series: an empty tape carrying the book's own words, so the page says why and not "no chart"."""
    class Empty(StubBarStage):
        def trading_series(self, interval, now=None):
            return None

        def reason(self, interval, now):
            return "the feed is delayed 15 min"

    app = App(Empty(None))
    app._publish_minute_tape(FIN)
    t = app.dashboard.minute_tape
    assert t.bars == () and "delayed 15 min" in t.reason and t.at == FIN
    nostage = App(None)
    nostage._publish_minute_tape(FIN)
    assert nostage.dashboard.minute_tape.bars == () and "bar" in nostage.dashboard.minute_tape.reason.lower()


def test_the_tape_mode_was_dropped():
    """A bar book that is ``shadow`` or ``off`` is named on the tape (the gate says ``bars_off`` then; the chart must not read as live)."""
    app = App(_stage(mode="shadow"))
    app._publish_minute_tape(FIN)
    assert app.dashboard.minute_tape.mode == "shadow"


# ------------------------------------------------------------------------------------------------- the gate inputs
def test_the_published_gate_inputs_were_not_the_gates():
    """What is published is the gate's own ``GateInputs`` for today's Eastern date: its ``prior`` is the very tuple the gate passes to the rule (not a copy)."""
    rt, _inp = runtime(DAY)
    app = App(_stage(), rt)
    app._publish_gate_inputs(FIN)
    got = app.dashboard.gate_inputs
    assert got is not None and got.day == DAY and got.prior is rt.inputs_for(DAY).prior


def test_the_gate_inputs_of_yesterday_were_dropped_after_midnight():
    """After midnight (or on a cycle where the gate has no inputs for the new date) the LAST GOOD inputs stay published: the chart can still draw yesterday's indicators, and
    the route uses them only for the session date they hold. A ``None`` never replaces them."""
    rt, _inp = runtime(DAY)
    app = App(_stage(), rt)
    app._publish_gate_inputs(FIN)
    first = app.dashboard.gate_inputs
    app._publish_gate_inputs(at(DAY + dt.timedelta(days=1), "06:00"))              # no inputs for the new date
    assert app.dashboard.gate_inputs is first
    app2 = App(_stage(), None)
    app2._publish_gate_inputs(FIN)                                                   # no gate object at all
    assert app2.dashboard.gate_inputs is None


def test_a_gate_inputs_publish_fault_stopped_the_cycle():
    class Bad:
        def inputs_for(self, day):
            raise RuntimeError("x")

    app = App(_stage(), Bad())
    app._publish_gate_inputs(FIN)                                                    # does not raise
    assert app.dashboard.gate_inputs is None


def test_the_gate_inputs_were_published_with_long_term_off():
    """The step reads the runtime only; with ``long_term`` off the runtime has prepared nothing, so nothing is published and nothing raises."""
    app = App(_stage(), runtime(DAY)[0].__class__(None))
    app._publish_gate_inputs(FIN)
    assert app.dashboard.gate_inputs is None


# ------------------------------------------------------------------------------------------------- the view copy
def test_the_chart_fields_are_declared_on_the_state_and_the_view():
    state = {f.name for f in dataclasses.fields(DashboardState)}
    view = {f.name for f in dataclasses.fields(CycleView)}
    assert {"minute_tape", "gate_inputs"} <= state and {"minute_tape", "gate_inputs"} <= view


def test_the_view_copy_dropped_the_tape():
    """``_capture_view`` copies both into the frozen ``CycleView``: a route reads the view, never the state, so a cycle published half way cannot tear the chart."""
    state = DashboardState()
    app = App(_stage(), runtime(DAY)[0], state)
    app._publish_minute_tape(FIN)
    app._publish_gate_inputs(FIN)
    view = _capture_view(state)
    assert view.minute_tape is state.minute_tape and view.gate_inputs is state.gate_inputs
    assert view.minute_tape is not None and view.gate_inputs is not None
    empty = _capture_view(DashboardState())
    assert empty.minute_tape is None and empty.gate_inputs is None


def test_the_chart_fields_sit_beside_intraday():
    """The three places in ``api.py`` follow the ``intraday`` pattern: each new line comes right after the ``intraday`` line (so the page branches that edit the lines around do
    not meet it)."""
    text = (ROOT / "src" / "tbot" / "web" / "api.py").read_text().splitlines()
    for pattern in (r"^    intraday: object \| None = None$", r"^            intraday=getattr\(state, \"intraday\", None\),$"):
        idx = [i for i, line in enumerate(text) if re.match(pattern, line)]
        assert idx, pattern
        for i in idx:
            window = "\n".join(text[i:i + 30])
            assert "minute_tape" in window and "gate_inputs" in window, pattern


# ------------------------------------------------------------------------------------------------- where the steps run
def _run_once_calls():
    tree = ast.parse(APP.read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Application")
    run_once = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "run_once")
    out = {}
    for n in ast.walk(run_once):
        if isinstance(n, ast.Call):
            name = getattr(n.func, "attr", getattr(n.func, "id", ""))
            out.setdefault(name, []).append(n.lineno)
    return out


def test_the_tape_was_published_before_the_bars_were_refreshed():
    """``_publish_minute_tape`` runs once a cycle, AFTER ``bar_stage.refresh`` (the book then holds this cycle's bars) and before the tick."""
    calls = _run_once_calls()
    assert len(calls.get("_publish_minute_tape", [])) == 1
    refresh = min(n for n in calls["refresh"])
    assert min(calls["_publish_minute_tape"]) > refresh
    assert max(calls["_publish_minute_tape"]) < min(calls["tick"])


def test_the_gate_inputs_were_published_before_they_were_prepared():
    """``_publish_gate_inputs`` runs once a cycle, right AFTER ``_prepare_long_term_gate`` (so this cycle's preparation is what is published) and before the tick."""
    calls = _run_once_calls()
    assert len(calls.get("_publish_gate_inputs", [])) == 1
    prep = calls["_prepare_long_term_gate"][0]
    pub = calls["_publish_gate_inputs"][0]
    assert prep < pub < min(calls["tick"])


def test_the_chart_publish_added_an_order_site():
    """The order sites are those of the base: ``broker.submit(`` 3 and ``OrderIntent(`` 2 in ``engine.py``, 0 and 4 in ``app.py``."""
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = APP.read_text()
    assert (engine.count("broker.submit("), engine.count("OrderIntent(")) == (3, 2)
    assert (app.count("broker.submit("), app.count("OrderIntent(")) == (0, 4)
    view_text = (ROOT / "src" / "tbot" / "paper_trading" / "web" / "tsla_chart_view.py").read_text()
    assert "submit(" not in view_text and "OrderIntent" not in view_text


def test_the_chart_publish_read_the_wall_clock_or_asked_a_provider():
    """The two steps are given the cycle clock and ask nobody: no ``datetime.now``, no request, no ``fetch`` in either method."""
    tree = ast.parse(APP.read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Application")
    for name in ("_publish_minute_tape", "_publish_gate_inputs"):
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
        text = ast.get_source_segment(APP.read_text(), fn)
        for bad in ("now(", "utcnow", "fetch", "requests", "httpx", "urlopen", "refresh("):
            assert bad not in text, (name, bad)


def test_the_chart_row_was_shipped_without_a_pending_row():
    """``app.py`` is on the paper path: without a row in the paper-change table the evening review prints UNLISTED PAPER CHANGE.

    7 Dec 2026 (chart go-live): the row was PENDING (built, not live) until the go-live commit, which stamps it with the verified chart head
    ``7985a2dc`` and the instant the change was on disk (19:15 ET); the row is then live from the first start that follows that instant."""
    from tbot.research import paper_changes as pc

    rows = {c.id: c for c in pc.PAPER_CHANGES}
    row = rows["tsla-chart"]
    assert not row.pending and row.commit == "7985a2dc" and row.kind == "build"
    assert row.written_at == dt.datetime(2026, 12, 7, 19, 15, tzinfo=ET) and row.written_at != pc.PENDING_WRITTEN_AT
    assert "display" in row.aim.lower() or "record" in row.aim.lower()
    assert pc.derive_live_from(row, [dt.datetime(2026, 12, 7, 17, 0, tzinfo=ET)]) is None, "the night join's restart came before the chart was on disk"
    assert pc.derive_live_from(row, [dt.datetime(2026, 12, 7, 17, 0, tzinfo=ET), dt.datetime(2026, 12, 7, 21, 30, tzinfo=ET)]) is not None


# --------------------------------------------------------------------------- a fault of any class (7 Dec 2026, the coordinator's survivor `app_tape_publish_may_raise`)
class _ModeRaises:
    """A bar stage whose ``mode`` property raises: ``getattr(stage, "mode", None)`` only hides AttributeError, so the fault reaches the step's OUTER handler."""

    def __init__(self, exc):
        self._exc = exc

    @property
    def mode(self):
        raise self._exc("the stage's mode could not be read")


class _BarsIterRaises:
    def __iter__(self):
        raise RuntimeError("the bars cannot be walked")

    def __bool__(self):
        return True


class _SeriesWithBadBars:
    bars = _BarsIterRaises()


class _StageWithBadBars:
    mode = "on"

    def trading_series(self, interval, now=None):
        return _SeriesWithBadBars()


def test_a_tape_publish_fault_of_another_class_stopped_the_cycle():
    """The tape step never raises, whatever the class of the fault (a cycle never raises): a ``RuntimeError``, a ``ValueError``, a ``KeyError``, a ``TypeError`` or an
    ``OSError`` raised where the inner handlers do not reach it leaves the cycle going and the chart's last tape in place. Narrowing the outer ``except Exception`` to one
    class (a planted defect of Part S, ``ZeroDivisionError``) would let every other class out."""
    import pytest

    for exc in (RuntimeError, ValueError, KeyError, TypeError, OSError):
        app = App(_ModeRaises(exc))
        last = object()
        app.dashboard.minute_tape = last
        try:
            app._publish_minute_tape(FIN)
        except Exception as raised:
            pytest.fail(f"{exc.__name__} stopped the cycle: {raised!r}")
        assert app.dashboard.minute_tape is last, f"{exc.__name__}: the last good tape was replaced by a faulted one"
    app = App(_StageWithBadBars())
    last = object()
    app.dashboard.minute_tape = last
    app._publish_minute_tape(FIN)                 # the series' bars raise while they are copied
    assert app.dashboard.minute_tape is last


def test_a_gate_inputs_publish_fault_of_another_class_stopped_the_cycle():
    """The same for the gate's inputs: a gate that raises any class of exception leaves the last good inputs and does not stop the cycle."""
    import pytest

    class Gate:
        def __init__(self, exc):
            self.exc = exc

        def inputs_for(self, day):
            raise self.exc("the prepared inputs could not be read")

    for exc in (RuntimeError, ValueError, KeyError, TypeError, OSError):
        app = App(_stage(), Gate(exc))
        last = object()
        app.dashboard.gate_inputs = last
        try:
            app._publish_gate_inputs(FIN)
        except Exception as raised:
            pytest.fail(f"{exc.__name__} stopped the cycle: {raised!r}")
        assert app.dashboard.gate_inputs is last
