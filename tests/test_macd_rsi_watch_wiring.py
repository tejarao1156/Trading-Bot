"""The MACD/RSI watcher traced from ``build()`` and from ``run_once``: built, called, and harmless.

"A component that is built, tested and never called is not a feature." The other watcher tests
prove the watcher works; these prove SOMEONE calls it, when, and that nothing it does can reach the
cycle's trading half. Each test is named after the way it goes wrong.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect

import pytest
from macd_rsi_support import now_after_close, retarget, signal_tape
from macd_rsi_watch_support import FakeQuotes

import tbot.app as app_module
from tbot.app import Application, build
from tbot.data.bars import BarSeries
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher
from tests.test_macd_rsi_wiring import DAY, QUIET_DAYS, _app

PAPER = {"TBOT_DRY_RUN": "false"}


class Reader(FakeQuotes):
    """The shared Webull reader as ``build`` wants it: the overlay, the TSLA bars and the lane."""

    def __init__(self) -> None:
        super().__init__({})

    def overlays(self, symbols):
        return {}

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        return None

    def bar_breaker_reason(self):
        return None


def _build(tmp_path, env=None, **kw):
    # the host's bar switch is armed unless a test says otherwise: off means no bars request at all
    return build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_WEBULL_BARS": "on", **PAPER,
                  **(env or {})}, **kw)


def _src(fn) -> ast.AST:
    import textwrap

    return ast.parse(textwrap.dedent(inspect.getsource(fn)))


# ------------------------------------------------------------------------------ built
def test_the_watcher_was_built_and_never_called():
    """The call path from the entry point: ``build`` makes it, ``run_once`` calls it exactly once,
    after the tick and after the strategy's own record, inside its own ``try`` that logs."""
    build_src = inspect.getsource(build)
    assert "_build_macd_rsi_watcher(" in build_src and "macd_rsi_watcher=macd_rsi_watcher" in build_src
    run = _src(Application.run_once)
    calls = [(n.lineno, ast.unparse(n)) for n in ast.walk(run) if isinstance(n, ast.Call)]
    watcher = [ln for ln, text in calls if text.startswith("self._run_macd_rsi_watcher(")]
    record = [ln for ln, text in calls if text.startswith("self._record_macd_rsi(")]
    tick = [ln for ln, text in calls if ".tick(" in text or text.startswith("self.engine.run(")]
    assert len(watcher) == 1 and len(record) == 1, (watcher, record)
    assert watcher[0] > record[0], "the watcher runs before the strategy's own record"
    assert tick and watcher[0] > max(tick), "the watcher runs before the tick (the TSLA exits)"
    # inside its own try whose handler logs and does not re-raise
    tries = [n for n in ast.walk(run) if isinstance(n, ast.Try)
             and any(isinstance(c, ast.Call) and ast.unparse(c).startswith("self._run_macd_rsi_watcher(")
                     for b in n.body for c in ast.walk(b))]
    assert len(tries) == 1
    handler = tries[0].handlers[0]
    assert ast.unparse(handler.type) == "Exception"
    assert not any(isinstance(n, ast.Raise) for n in ast.walk(handler))
    assert "log.exception" in ast.unparse(handler)
    method = ast.unparse(_src(Application._run_macd_rsi_watcher))
    assert "watcher.run_cycle(at)" in method and "if watcher is not None" in method


def test_the_watcher_was_built_on_paper_with_a_reader_and_only_then(tmp_path):
    reader = Reader()
    app = _build(tmp_path / "paper", quotes_source=reader)
    try:
        watcher = app.macd_rsi_watcher
        assert isinstance(watcher, MacdRsiWatcher)
        # the gate yields to the TSLA bars reader's breaker; there is no chain builder unarmed
        assert watcher._gate._tsla_bars_hold == reader.bar_breaker_reason
        assert watcher._config["macd_rsi_watch_enabled"] is True
    finally:
        app.close()
    for label, env, kw in (
            ("no reader", {}, {}),
            ("switched off", {"TBOT_MACD_RSI_WATCH_ENABLED": "false"}, {"quotes_source": Reader()}),
            ("a prod profile", {"TBOT_PROFILE": "prod"}, {"quotes_source": Reader()}),
            ("real-money credentials", {"IBKR_ACCOUNT": "set"}, {"quotes_source": Reader()}),
            ("a reporting process", {}, {"quotes_source": Reader(), "read_only": True})):
        other = _build(tmp_path / label.replace(" ", "_"), env, **kw)
        try:
            assert other.macd_rsi_watcher is None, label
        finally:
            other.close()


@pytest.mark.parametrize("spelling", [None, "", "0", "false", "off", "no", " OFF "])
def test_the_watcher_ran_with_the_bar_switch_off(tmp_path, spelling):
    """The host's bar switch is the one place that says "ask the venue for bars". With it off the
    watcher was still built: a Webull bars request stood ready, and an empty ``bars`` directory
    appeared on disk. Off means no watcher, no request and nothing on disk."""
    env = {} if spelling is None else {"TBOT_WEBULL_BARS": spelling}
    reader = Reader()
    app = build({"TBOT_DATA_DIR": str(tmp_path), **PAPER, **env}, quotes_source=reader)
    try:
        assert app.macd_rsi_watcher is None
        assert app.bar_stage.mode == "off"
        assert reader.calls == []
        assert not (tmp_path / "bars").exists()
        assert not (tmp_path / "macd_rsi_watch").exists()
    finally:
        app.close()


@pytest.mark.parametrize("mode", ["shadow", "on"])
def test_the_watcher_was_absent_in_a_bar_mode_that_asks_the_venue(tmp_path, mode):
    """The converse: shadow and on both fetch and record bars, so both carry the watcher."""
    app = _build(tmp_path, {"TBOT_WEBULL_BARS": mode}, quotes_source=Reader())
    try:
        assert isinstance(app.macd_rsi_watcher, MacdRsiWatcher)
    finally:
        app.close()


def test_the_watcher_was_built_on_a_reader_without_its_lane(tmp_path):
    """A reader that cannot serve the record-only lane made every SPY and QQQ cycle log a stack
    trace. No lane, no watcher, and one boot line that says so."""

    class NoLane:
        def overlays(self, symbols):
            return {}

        def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
            return None

        def bar_breaker_reason(self):
            return None

    app = _build(tmp_path, quotes_source=NoLane())
    try:
        assert app.macd_rsi_watcher is None
    finally:
        app.close()


def test_the_watcher_read_a_tsla_tape_that_was_not_the_applications_own(tmp_path):
    """The learned TSLA profile reads the application's own bar book (no request, one tape)."""
    app = _build(tmp_path, quotes_source=Reader())
    try:
        seen = []
        stage = app.bar_stage

        def final(interval, now=None):
            seen.append((interval, now))
            return BarSeries("TSLA", "1m", [])

        stage.trading_series = final
        at = dt.datetime(2026, 10, 19, 11, 0, tzinfo=dt.UTC)
        assert app.macd_rsi_watcher._tsla_bars(at) == []
        assert seen == [("1m", at)]
        stage.trading_series = lambda interval, now=None: 1 / 0     # a failing book is not fatal
        assert app.macd_rsi_watcher._tsla_bars(at) == []
    finally:
        app.close()


# ------------------------------------------------------------------------------ called
@pytest.fixture()
def call_tape():
    return retarget(signal_tape("call"), QUIET_DAYS)


def test_the_watcher_ran_before_the_tsla_exits_or_raised_into_the_cycle(tmp_path, call_tape,
                                                                         monkeypatch):
    """Through a whole cycle: the tick, the strategy's record, THEN the watcher, once, with the
    cycle clock; and a watcher that raises costs the cycle nothing."""
    app = _app(tmp_path, call_tape)
    try:
        order: list[str] = []
        real_tick = app.engine.tick
        real_record = app._record_macd_rsi

        def tick(*a, **k):
            order.append("tick")
            return real_tick(*a, **k)

        def record(result):
            order.append("record")
            return real_record(result)

        class Stub:
            def run_cycle(self, at, **kw):          # N3a: the loop may pass ``room_s`` (join hunk)
                order.append(("watcher", at))
                return {}

        monkeypatch.setattr(app.engine, "tick", tick)
        monkeypatch.setattr(app, "_record_macd_rsi", record)
        app.macd_rsi_watcher = Stub()
        at = now_after_close(DAY, call_tape.fires_at, 30).astimezone(dt.UTC)
        result = app.run_once(at)
        assert result is not None
        assert order[0] == "tick" and "record" in order
        watcher_calls = [o for o in order if isinstance(o, tuple)]
        assert len(watcher_calls) == 1 and watcher_calls[0][1].astimezone(dt.UTC) == at
        assert order.index("record") < order.index(watcher_calls[0])

        class Boom:
            def run_cycle(self, at, **kw):
                raise RuntimeError("the watcher blew up")

        app.macd_rsi_watcher = Boom()
        after = app.run_once(at + dt.timedelta(minutes=1))
        assert after is not None, "a raising watcher took the cycle down"
    finally:
        app.close()


def test_a_watcher_that_placed_an_order_sat_in_the_application():
    """The application holds the watcher only as something with ``run_cycle``; nothing about the
    broker or the engine is handed to it."""
    params = set(inspect.signature(MacdRsiWatcher.__init__).parameters)
    # N13 dropped ``bar_recorder`` (the watcher keeps no bar book); N3b added ``bars_deadline_s``
    assert params == {"self", "quotes", "data_dir", "config", "env", "gate", "watch_log",
                      "core_module", "tsla_bars", "bars_deadline_s"}
    build_fn = inspect.getsource(app_module._build_macd_rsi_watcher)
    for forbidden in ("broker", "engine", "portfolio", "submit"):
        assert forbidden not in build_fn.lower().replace("record only", ""), forbidden


# ------------------------------------------------------------------ what app.py SAYS (N13, N14)
def _boot_lines(fn, *args, **kw) -> list[str]:
    """Every message the application's own logger writes while ``fn`` runs (``build`` can drop a
    caplog handler, so this listens on the logger itself)."""
    import logging

    seen: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    keep = _Keep(level=logging.DEBUG)
    old = app_module.log.level
    app_module.log.addHandler(keep)
    app_module.log.setLevel(logging.DEBUG)
    try:
        fn(*args, **kw)
    finally:
        app_module.log.removeHandler(keep)
        app_module.log.setLevel(old)
    return seen


def _watcher_config(tmp_path):
    from tbot.config import load_config

    return {**load_config({}), "data_dir": str(tmp_path / "data")}


def test_the_watcher_boot_line_still_said_spy_and_qqq(tmp_path):
    """N13 (20 Nov 2026): the operator's words, 19 Nov 11:07 ET, "I don't want that to trade for spy and
    qqq". The watcher watches TSLA only; the boot line said "SPY and QQQ shadow trades ... a pre-market
    look for TSLA, SPY and QQQ", which is the first thing the operator reads after the restart."""
    from types import SimpleNamespace

    lines = _boot_lines(app_module._build_macd_rsi_watcher, _watcher_config(tmp_path), Reader(), None,
                        SimpleNamespace(mode="on"), read_only=False, env={})
    on = [m for m in lines if m.startswith("macd_rsi watcher: ON")]
    assert len(on) == 1, lines
    line = on[0]
    assert "TSLA only" in line and "record only" in line, line
    assert "SPY and QQQ shadow" not in line and "TSLA, SPY and QQQ" not in line, line
    assert "SPY and QQQ were removed" in line, line


def test_the_watcher_no_reader_warning_still_named_the_spy_and_qqq_pages(tmp_path):
    """With no Webull data reader the watcher has nothing to ask: the warning said the SPY and QQQ pages
    would say NO DATA. After N13 the page that goes quiet is TSLA's."""
    lines = _boot_lines(app_module._build_macd_rsi_watcher, _watcher_config(tmp_path), None, None,
                        None, read_only=False, env={})
    warned = [m for m in lines if "no Webull data reader was built" in m]
    assert len(warned) == 1, lines
    assert "SPY" not in warned[0] and "QQQ" not in warned[0], warned[0]
    assert "TSLA" in warned[0], warned[0]


def test_app_py_still_said_the_watcher_watches_spy_and_qqq():
    """Every sentence in ``app.py`` that names SPY or QQQ says they were REMOVED (N13): the field
    docstring, the cycle's comment and the boot lines were the places that said otherwise."""
    import pathlib
    import re

    text = pathlib.Path(app_module.__file__).read_text()
    bad = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.replace("REMOVE-SPY-QQQ-PYTH", "")        # a file name is not a sentence
        if re.search(r"\b(SPY|QQQ)\b", line) and not re.search(r"removed|N13", line):
            bad.append((number, line.strip()))
    # a name in a longer sentence is read with its neighbours: the sentence must say it somewhere
    for number, _line in list(bad):
        window = " ".join(text.splitlines()[max(0, number - 3):number + 2])
        if re.search(r"removed|N13", window):
            bad = [b for b in bad if b[0] != number]
    assert not bad, f"app.py still describes a watcher that asks for SPY or QQQ: {bad}"


def _boot_pyth(tmp_path, env):
    import respx

    seen: list[str] = []
    with respx.mock(assert_all_called=False):
        seen = _boot_lines(build, {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **env})
    return seen


def test_the_pyth_warning_still_said_the_rotation_was_empty(tmp_path):
    """N14 (20 Nov 2026): with ``TBOT_STANDBY_PYTH=0`` the WARNING said "with the rotation empty ... no
    mark is ever corrected". The rotation is not empty while the stockanalysis quote votes in session,
    so the line overclaimed; and it said nothing of why pyth was switched off. The prefix stays exactly
    (the go-live check ``phase1_spy_pyth.py`` counts it), the tail says what is true."""
    prefix = "TBOT_STANDBY_PYTH=0: Pyth's independent spot vote is removed entirely"
    lines = _boot_pyth(tmp_path / "a", {"TBOT_STANDBY_PYTH": "0"})
    pyth = [m for m in lines if m.startswith(prefix)]
    assert len(pyth) == 1, [m for m in lines if "yth" in m]
    text = pyth[0]
    assert "never constructed" in text and "never asked" in text, text
    assert "28 Sep 2026" in text and "403" in text, text
    assert "with the rotation empty" not in text, text
    assert "stockanalysis quote" in text and "in session" in text, text

    both = _boot_pyth(tmp_path / "b", {"TBOT_STANDBY_PYTH": "0", "TBOT_STANDBY_STOCKANALYSIS": "0"})
    two = [m for m in both if m.startswith(prefix)]
    assert len(two) == 1, both
    assert "holds no source at all" in two[0] and "uncorroborated" in two[0], two[0]

    on = _boot_pyth(tmp_path / "c", {})
    assert not [m for m in on if m.startswith(prefix)], "pyth was reported removed with the switch on"
